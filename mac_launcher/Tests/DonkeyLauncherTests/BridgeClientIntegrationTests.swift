import XCTest
@testable import DonkeyLauncher

/// 与 Fixtures/fake_bridge.py 的真实子进程联调，
/// 以及乱序响应按 id 匹配的验证。
final class BridgeClientIntegrationTests: XCTestCase {
    private var spawned: [BridgeClient] = []

    override func tearDown() {
        // 只清理自己 spawn 的进程。
        for client in spawned where client.isRunning {
            client.sendSignal(SIGKILL)
        }
        spawned = []
        super.tearDown()
    }

    private func spawn(_ command: [String]) throws -> BridgeClient {
        let client = try TestSupport.makeClient(command: command)
        spawned.append(client)
        return client
    }

    private func spawnFakeBridge() throws -> BridgeClient {
        try spawn([TestSupport.python3Path, TestSupport.fakeBridgePath])
    }

    // MARK: - menu

    func testMenuReturnsElevenItems() async throws {
        let client = try spawnFakeBridge()
        let data = try await client.request("menu")
        let menu = try data.decoded(MenuData.self)

        XCTAssertEqual(menu.items.count, 11)
        XCTAssertEqual(menu.items.map(\.no), Array(1...11))
        XCTAssertEqual(menu.items.map(\.id), [
            "create_car", "open", "clear_data", "backup_data", "restore_data",
            "drive", "drifter_console", "web", "donkey_ui", "train_local", "train_online",
        ])
        XCTAssertEqual(menu.items.map(\.category), [
            "管理", "管理", "数据", "数据", "数据", "驾驶", "驾驶", "筛选", "筛选", "训练", "训练",
        ])
        XCTAssertEqual(
            menu.items.filter { $0.kind == .generic }.map(\.id),
            ["create_car", "donkey_ui", "train_local"]
        )

        let createCar = try XCTUnwrap(menu.items.first { $0.id == "create_car" })
        XCTAssertEqual(createCar.options.map(\.name), ["folder", "template", "overwrite"])
        XCTAssertEqual(createCar.options.first?.required, true)
        XCTAssertNil(createCar.options[1].default)

        let trainLocal = try XCTUnwrap(menu.items.first { $0.id == "train_local" })
        XCTAssertEqual(trainLocal.options.map(\.name), ["tub", "model", "type", "transfer"])

        await client.shutdown()
    }

    // MARK: - preview / run

    func testPreviewReturnsCommand() async throws {
        let client = try spawnFakeBridge()
        let data = try await client.request(
            "preview",
            params: BridgeOps.itemParams(itemId: "create_car", values: ["folder": "mycar"])
        )
        let preview = try data.decoded(PreviewData.self)
        XCTAssertFalse(preview.command.isEmpty)
        XCTAssertEqual(preview.command.first, "donkey")
        XCTAssertTrue(preview.command.contains("folder=mycar"))

        await client.shutdown()
    }

    func testRunEmitsLogsAndExitCode() async throws {
        let client = try spawnFakeBridge()
        let collector = EventCollector()
        client.onEvent = { collector.record($0) }

        let data = try await client.request(
            "run",
            params: BridgeOps.itemParams(itemId: "train_local", values: ["tub": "./data"])
        )
        let run = try data.decoded(RunData.self)

        // 事件行先于 result 行写出，onEvent 同步分发：
        // 到这里 run 的日志事件必然已全部送达收集器。
        XCTAssertEqual(run.exitCode, 0)
        XCTAssertEqual(run.command.first, "donkey")

        let logs = collector.logs
        XCTAssertGreaterThanOrEqual(logs.count, 4, "run 至少发出 4 条 log 事件")
        XCTAssertTrue(logs.contains { $0.source == .car && $0.stream == .stdout })
        XCTAssertTrue(logs.contains { $0.source == .task && $0.stream == .stdout })
        XCTAssertTrue(logs.contains { $0.source == .task && $0.stream == .stderr })

        let exits = collector.procExits
        XCTAssertEqual(exits.count, 1)
        XCTAssertEqual(exits.first?.source, .task)
        XCTAssertEqual(exits.first?.code, 0)
        XCTAssertNil(exits.first?.signal)

        await client.shutdown()
    }

    // MARK: - shutdown

    func testShutdownExitsProcess() async throws {
        let client = try spawnFakeBridge()
        let result = try await client.request("shutdown")
        XCTAssertEqual(result, .null)

        let exited = await TestSupport.waitUntil(timeout: 5) { !client.isRunning }
        XCTAssertTrue(exited, "shutdown 后 bridge 进程应退出")
        XCTAssertFalse(client.isRunning)
    }

    // MARK: - 乱序响应按 id 匹配

    func testOutOfOrderResponsesMatchByID() async throws {
        // 假 bridge：读满两个请求后**倒序**回响应（模拟乱序到达），
        // 之后对 shutdown 回 ok 并退出。
        let script = """
        import sys, json
        buf = []
        def reply(o):
            sys.stdout.write(json.dumps({"id": o["id"], "type": "result", "ok": True, "data": {"echo": o.get("op")}, "error": None}) + "\\n")
            sys.stdout.flush()
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            o = json.loads(line)
            if len(buf) < 2:
                buf.append(o)
                if len(buf) == 2:
                    for r in reversed(buf):
                        reply(r)
                continue
            if o.get("op") == "shutdown":
                sys.stdout.write(json.dumps({"id": o["id"], "type": "result", "ok": True, "data": None, "error": None}) + "\\n")
                sys.stdout.flush()
                break
            reply(o)
        """
        let client = try spawn([TestSupport.python3Path, "-u", "-c", script])

        // 两个请求同时在途；脚本读满两行才倒序应答。
        async let first = client.request("alpha")
        async let second = client.request("beta")
        let firstData = try await first
        let secondData = try await second

        XCTAssertEqual(firstData["echo"]?.stringValue, "alpha")
        XCTAssertEqual(secondData["echo"]?.stringValue, "beta")

        let shutdown = try await client.request("shutdown")
        XCTAssertEqual(shutdown, .null)
        let exited = await TestSupport.waitUntil(timeout: 5) { !client.isRunning }
        XCTAssertTrue(exited)
    }

    // MARK: - ok=false 错误映射

    func testRequestErrorSurfacesCodeAndMessage() async throws {
        let client = try spawnFakeBridge()
        do {
            _ = try await client.request("不存在的op")
            XCTFail("应当抛出 BridgeRequestError")
        } catch let error as BridgeRequestError {
            XCTAssertEqual(error.code, "unsupported_op")
            XCTAssertFalse(error.message.isEmpty)
        }
        await client.shutdown()
    }

    // MARK: - Wave 2 op 与 fake_bridge 联调

    func testWave2LaunchOpsAgainstFakeBridge() async throws {
        let client = try spawnFakeBridge()
        let collector = EventCollector()
        client.onEvent = { collector.record($0) }

        // drive.status：解析 + canned running 状态。
        let driveStatus = try await client.request("drive.status")
        let drive = try driveStatus.decoded(DriveStatusInfo.self)
        XCTAssertTrue(drive.running)
        XCTAssertEqual(drive.web.pid, 4242)
        XCTAssertEqual(drive.car.pid, 4243)
        XCTAssertEqual(drive.url, "http://127.0.0.1:8000/drive")

        // web.status：解析 + owned 标记。
        let webStatus = try await client.request("web.status")
        let web = try webStatus.decoded(WebStatusInfo.self)
        XCTAssertTrue(web.running)
        XCTAssertTrue(web.owned)
        XCTAssertEqual(web.backendPort, 8000)

        // projects.scan：列表解析。
        let projectsData = try await client.request("projects.scan")
        let projects = try projectsData.decoded(ProjectsInfo.self)
        XCTAssertEqual(projects.projects.count, 2)
        XCTAssertEqual(projects.projects.first?.name, "mycar")

        // data.list_backups：path/bytes/mtime 解析。
        let backupsData = try await client.request("data.list_backups")
        let backups = try backupsData.decoded(BackupsInfo.self)
        XCTAssertEqual(backups.archives.count, 2)
        XCTAssertEqual(backups.archives[0].bytes, 524288)
        XCTAssertEqual(backups.archives[0].mtime, 1765000000, accuracy: 0.001)

        // drifter.discover：URL 解析。
        let drifterData = try await client.request("drifter.discover")
        let drifter = try drifterData.decoded(DrifterInfo.self)
        XCTAssertEqual(drifter.url, "http://192.168.1.50:8080")

        // drive.start：stage 事件流 + 启动结果。
        let startData = try await client.request("drive.start")
        let start = try startData.decoded(DriveStartInfo.self)
        XCTAssertFalse(start.reused)
        XCTAssertEqual(start.webPid, 4242)
        let stages = collector.events.compactMap { event -> String? in
            guard case .status(let status) = event,
                  status.domain == .drive,
                  let stage = status.data["stage"]?.stringValue else { return nil }
            return stage
        }
        XCTAssertEqual(
            stages, ["sweeped", "starting_web", "web_ready", "starting_car", "launched"])

        await client.shutdown()
        let exited = await TestSupport.waitUntil(timeout: 5) { !client.isRunning }
        XCTAssertTrue(exited, "shutdown 后 bridge 进程应退出")
    }
}
