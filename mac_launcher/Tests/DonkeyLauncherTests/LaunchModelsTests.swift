import XCTest
@testable import DonkeyLauncher

/// Wave 2 模型解析与状态映射测试：
/// drive.status / web.status 解析、stage 中文映射、URL 卡逻辑、data 列表解析。
final class LaunchModelsTests: XCTestCase {

    // MARK: - drive.status 解析

    func testDriveStatusDecoding() throws {
        let raw = """
        {"running": true, "web": {"running": true, "pid": 4242},
         "car": {"running": false, "pid": null},
         "url": "http://127.0.0.1:8000/drive",
         "instance": {"pid": 4242, "frontend_port": 8000}}
        """
        let info = try JSONDecoder().decode(
            DriveStatusInfo.self, from: Data(raw.utf8))
        XCTAssertTrue(info.running)
        XCTAssertTrue(info.web.running)
        XCTAssertEqual(info.web.pid, 4242)
        XCTAssertFalse(info.car.running)
        XCTAssertNil(info.car.pid)
        XCTAssertEqual(info.url, "http://127.0.0.1:8000/drive")
        XCTAssertEqual(info.instance?["pid"]?.intValue, 4242)
    }

    func testDriveStatusDecodingStoppedInstance() throws {
        let raw = """
        {"running": false, "web": {"running": false, "pid": null},
         "car": {"running": false, "pid": null}, "url": null, "instance": null}
        """
        let info = try JSONDecoder().decode(
            DriveStatusInfo.self, from: Data(raw.utf8))
        XCTAssertFalse(info.running)
        XCTAssertNil(info.url)
        XCTAssertNil(info.instance)
    }

    // MARK: - web.status 解析

    func testWebStatusDecodingRunning() throws {
        let raw = """
        {"running": true, "pid": 5242, "owned": false,
         "backend_port": 8000, "url": "http://127.0.0.1:8000/"}
        """
        let info = try JSONDecoder().decode(
            WebStatusInfo.self, from: Data(raw.utf8))
        XCTAssertTrue(info.running)
        XCTAssertEqual(info.pid, 5242)
        XCTAssertFalse(info.owned, "外部实例 owned=false → UI 显示复用提示")
        XCTAssertEqual(info.backendPort, 8000)
        XCTAssertEqual(info.url, "http://127.0.0.1:8000/")
    }

    func testWebStatusDecodingStopped() throws {
        let raw = """
        {"running": false, "pid": null, "owned": false,
         "backend_port": null, "url": null}
        """
        let info = try JSONDecoder().decode(
            WebStatusInfo.self, from: Data(raw.utf8))
        XCTAssertFalse(info.running)
        XCTAssertNil(info.pid)
        XCTAssertNil(info.backendPort)
        XCTAssertNil(info.url)
    }

    // MARK: - drive.start / web.start 解析

    func testDriveStartInfoDecoding() throws {
        let raw = """
        {"url": "http://127.0.0.1:8000/drive", "reused": true,
         "web_pid": 4242, "car_pid": null, "backend_port": 8000}
        """
        let info = try JSONDecoder().decode(
            DriveStartInfo.self, from: Data(raw.utf8))
        XCTAssertTrue(info.reused)
        XCTAssertNil(info.carPid)
        XCTAssertEqual(info.backendPort, 8000)
    }

    func testWebStartInfoDecoding() throws {
        let raw = #"{"url": "http://127.0.0.1:8000/", "pid": 5242, "backend_port": 8001}"#
        let info = try JSONDecoder().decode(
            WebStartInfo.self, from: Data(raw.utf8))
        XCTAssertEqual(info.pid, 5242)
        XCTAssertEqual(info.backendPort, 8001)
    }

    func testStopInfoDecoding() throws {
        let raw = #"{"stopped": ["car", "web"]}"#
        let info = try JSONDecoder().decode(StopInfo.self, from: Data(raw.utf8))
        XCTAssertEqual(info.stopped, ["car", "web"])
    }

    // MARK: - stage 中文映射

    func testDriveStageLabels() {
        XCTAssertEqual(DriveStage(raw: "sweeped").label, "已清扫残留进程")
        XCTAssertEqual(DriveStage(raw: "reused_instance").label, "复用运行中的 Web UI")
        XCTAssertEqual(DriveStage(raw: "starting_web").label, "正在启动 Web UI…")
        XCTAssertEqual(DriveStage(raw: "web_ready").label, "Web UI 就绪")
        XCTAssertEqual(DriveStage(raw: "starting_car").label, "正在启动车端…")
        XCTAssertEqual(DriveStage(raw: "launched").label, "已启动")
        // 未知 stage 原样透传。
        XCTAssertEqual(DriveStage(raw: "something_new").label, "something_new")
        XCTAssertEqual(DriveStage(raw: "something_new"), .unknown("something_new"))
    }

    func testWebStageLabels() {
        XCTAssertEqual(WebStage(raw: "starting").label, "正在启动…")
        XCTAssertEqual(WebStage(raw: "ready").label, "已就绪")
        XCTAssertEqual(WebStage(raw: "custom").label, "custom")
    }

    // MARK: - URL 卡逻辑

    func testUrlCardModelValid() {
        let model = UrlCardModel("http://127.0.0.1:8000/drive")
        XCTAssertTrue(model.isValid)
        XCTAssertEqual(model.display, "http://127.0.0.1:8000/drive")
        XCTAssertEqual(model.copyText, "http://127.0.0.1:8000/drive")
        XCTAssertEqual(model.openURL?.absoluteString, "http://127.0.0.1:8000/drive")
    }

    func testUrlCardModelInvalid() {
        for raw in [nil, "", "not a url", "http://"] {
            let model = UrlCardModel(raw)
            XCTAssertFalse(model.isValid, "raw=\(String(describing: raw)) 应无效")
            XCTAssertNil(model.copyText, "raw=\(String(describing: raw)) 不应可复制")
            XCTAssertNil(model.openURL, "raw=\(String(describing: raw)) 不应可打开")
        }
        XCTAssertEqual(UrlCardModel(nil).display, "—")
        XCTAssertEqual(UrlCardModel("").display, "—")
    }

    // MARK: - data 列表解析

    func testBackupsDecoding() throws {
        let raw = """
        {"archives": [
          {"path": "/tmp/a.tar.gz", "bytes": 524288, "mtime": 1765000000},
          {"path": "/tmp/b.tar.gz", "bytes": 1572864, "mtime": 1765440000}
        ]}
        """
        let info = try JSONDecoder().decode(BackupsInfo.self, from: Data(raw.utf8))
        XCTAssertEqual(info.archives.count, 2)
        XCTAssertEqual(info.archives[0].path, "/tmp/a.tar.gz")
        XCTAssertEqual(info.archives[0].bytes, 524288)
        XCTAssertEqual(info.archives[0].mtime, 1765000000, accuracy: 0.001)
        XCTAssertEqual(info.archives[1].id, "/tmp/b.tar.gz")
    }

    func testProjectsDecoding() throws {
        let raw = """
        {"projects": [{"path": "/Users/demo/projects/mycar", "name": "mycar"}]}
        """
        let info = try JSONDecoder().decode(ProjectsInfo.self, from: Data(raw.utf8))
        XCTAssertEqual(info.projects.count, 1)
        XCTAssertEqual(info.projects[0].name, "mycar")
        XCTAssertEqual(info.projects[0].id, "/Users/demo/projects/mycar")
    }

    func testDataClearBackupRestoreDecoding() throws {
        let clear = try JSONDecoder().decode(
            DataClearInfo.self, from: Data(#"{"removed": 42}"#.utf8))
        XCTAssertEqual(clear.removed, 42)

        let backup = try JSONDecoder().decode(
            DataBackupInfo.self,
            from: Data(#"{"archive": "/tmp/a.tar.gz", "bytes": 1024}"#.utf8))
        XCTAssertEqual(backup.archive, "/tmp/a.tar.gz")
        XCTAssertEqual(backup.bytes, 1024)

        let restore = try JSONDecoder().decode(
            DataRestoreInfo.self, from: Data(#"{"restored": true}"#.utf8))
        XCTAssertTrue(restore.restored)
    }

    func testTrainOnlineDecoding() throws {
        let info = try JSONDecoder().decode(
            TrainOnlineInfo.self, from: Data(#"{"exit_code": 0}"#.utf8))
        XCTAssertEqual(info.exitCode, 0)
    }

    // MARK: - 错误文案

    func testErrorTextForNotFound() {
        let error = BridgeRequestError(
            code: "not_found",
            message: "未找到 Drifter Console（请确认车辆已开机并与本机在同一局域网）")
        // not_found：透传 bridge 友好 message，不带 code 前缀。
        XCTAssertEqual(BridgeErrorText.describe(error), error.message)
    }

    func testErrorTextForOtherCodes() {
        let error = BridgeRequestError(code: "invalid_project", message: "不是有效项目")
        XCTAssertEqual(BridgeErrorText.describe(error), "[invalid_project] 不是有效项目")
    }

    func testErrorTextForTransportErrors() {
        XCTAssertEqual(BridgeErrorText.describe(BridgeClientError.notRunning), "bridge 未运行")
        XCTAssertEqual(
            BridgeErrorText.describe(BridgeClientError.processExited),
            "bridge 进程已退出")
        XCTAssertEqual(
            BridgeErrorText.describe(BridgeClientError.brokenPipe),
            "与 bridge 的连接已断开")
    }

    // MARK: - 格式化

    func testByteFormat() {
        XCTAssertEqual(ByteFormat.string(0), "0 B")
        XCTAssertEqual(ByteFormat.string(512), "512 B")
        XCTAssertEqual(ByteFormat.string(1023), "1023 B")
        XCTAssertEqual(ByteFormat.string(1024), "1.0 KB")
        XCTAssertEqual(ByteFormat.string(1536), "1.5 KB")
        XCTAssertEqual(ByteFormat.string(524288), "512.0 KB")
        XCTAssertEqual(ByteFormat.string(1048576), "1.0 MB")
    }

    func testEpochFormatUTC() {
        // 1765000000 = 2025-12-06 05:46:40 UTC（python datetime 精确值）
        XCTAssertEqual(
            EpochFormat.string(1765000000, timeZone: TimeZone(identifier: "UTC")!),
            "2025-12-06 05:46")
        // 0 视为无效 → 占位。
        XCTAssertEqual(EpochFormat.string(0, timeZone: TimeZone(identifier: "UTC")!), "—")
    }
}
