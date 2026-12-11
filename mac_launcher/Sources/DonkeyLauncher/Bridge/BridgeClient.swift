import Foundation

/// 通过 stdin/stdout NDJSON 与 bridge 子进程通信的客户端。
///
/// - 按行编解码 NDJSON（JSONEncoder / JSONDecoder）；
/// - 请求/响应按 `id` 关联，乱序到达也能正确匹配；
/// - 事件流：`events: AsyncStream<BridgeEvent>`（另有同步回调 `onEvent`，回调先于响应送达）；
/// - `shutdown()` 发 shutdown 并等待进程退出；
/// - bridge 的 stderr 逐行并入 bridge 日志（`log` 事件，source=bridge, stream=stderr）。
///
/// 注：管道读写使用 POSIX read/write 直接操作 fd。
/// 本机（macOS 27 / 新 swift-foundation）`FileHandle.readData(ofLength:)`
/// 对管道会永久阻塞（写侧正常），故读写均绕开 FileHandle 缓冲 API。
final class BridgeClient {

    // MARK: - 状态

    private let configuration: BridgeConfiguration

    private let process = Process()
    private let stdinPipe = Pipe()
    private let stdoutPipe = Pipe()
    private let stderrPipe = Pipe()

    private let lock = NSLock()
    /// 仅用于串行化 stdin 写入（写可能阻塞，不能与状态锁共用）。
    private let writeLock = NSLock()
    private var nextRequestID = 1
    private var pending: [Int: CheckedContinuation<JSONValue, Error>] = [:]
    private var exitWaiters: [UUID: CheckedContinuation<Void, Never>] = [:]
    private var terminationStatus: Int32?
    private var didStart = false

    /// 事件流（单一消费者语义；同步回调 `onEvent` 可并用）。
    let events: AsyncStream<BridgeEvent>
    private let eventContinuation: AsyncStream<BridgeEvent>.Continuation

    /// 同步事件回调，在读线程上按行顺序调用（先于对应响应送达）。
    var onEvent: ((BridgeEvent) -> Void)?

    /// bridge 进程退出回调（terminationStatus）。
    var onExit: ((Int32) -> Void)?

    // MARK: - 生命周期

    init(configuration: BridgeConfiguration = .resolve()) {
        self.configuration = configuration
        var continuation: AsyncStream<BridgeEvent>.Continuation!
        events = AsyncStream { continuation = $0 }
        eventContinuation = continuation
    }

    /// 启动 bridge 子进程并拉起读循环。
    func start() throws {
        // 写入已退出进程的 stdin 会触发 SIGPIPE，忽略后转为写错误，避免杀掉 App。
        signal(SIGPIPE, SIG_IGN)

        guard let executable = configuration.command.first else {
            throw BridgeClientError.spawnFailed("bridge 命令为空")
        }

        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = Array(configuration.command.dropFirst())
        process.currentDirectoryURL = configuration.currentDirectory
        if let extra = configuration.environment {
            process.environment = ProcessInfo.processInfo.environment.merging(extra) { _, new in new }
        }
        process.standardInput = stdinPipe
        process.standardOutput = stdoutPipe
        process.standardError = stderrPipe

        process.terminationHandler = { [weak self] proc in
            self?.handleProcessExit(status: proc.terminationStatus)
        }

        do {
            try process.run()
        } catch {
            throw BridgeClientError.spawnFailed(String(describing: error))
        }

        lock.lock()
        didStart = true
        lock.unlock()

        startReader(
            fileDescriptor: stdoutPipe.fileHandleForReading.fileDescriptor,
            onLine: { [weak self] line in self?.handleLine(line) },
            onEnd: { [weak self] in self?.handleStdoutEOF() }
        )
        startReader(
            fileDescriptor: stderrPipe.fileHandleForReading.fileDescriptor,
            onLine: { [weak self] line in
                self?.emit(.log(LogEvent(stream: .stderr, source: .bridge, text: line)))
            },
            onEnd: {}
        )
    }

    var isRunning: Bool {
        lock.lock()
        defer { lock.unlock() }
        return didStart && terminationStatus == nil
    }

    var processIdentifier: Int32? {
        lock.lock()
        defer { lock.unlock() }
        guard didStart, terminationStatus == nil else { return nil }
        let pid = process.processIdentifier
        return pid > 0 ? pid : nil
    }

    // MARK: - 请求

    /// 发送请求并等待对应 `id` 的结果；`ok=false` 抛 `BridgeRequestError`。
    func request(_ op: String, params: JSONValue = .object([:])) async throws -> JSONValue {
        lock.lock()
        let id = nextRequestID
        nextRequestID += 1
        lock.unlock()

        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<JSONValue, Error>) in
                lock.lock()
                pending[id] = continuation
                let alreadyCancelled = Task.isCancelled
                lock.unlock()

                if alreadyCancelled {
                    finishPending(id: id, with: .failure(CancellationError()))
                    return
                }

                do {
                    let line = try NDJSONCodec.encodeRequestLine(
                        BridgeRequest(id: id, op: op, params: params)
                    )
                    try writeStdin(line)
                } catch {
                    finishPending(id: id, with: .failure(error))
                }
            }
        } onCancel: { [weak self] in
            self?.finishPending(id: id, with: .failure(CancellationError()))
        }
    }

    /// 发 shutdown 请求（吞掉错误；进程退出时挂起的请求会以 `processExited` 结束）。
    func sendShutdownRequest() async {
        _ = try? await request("shutdown", params: .object([:]))
    }

    /// 发 shutdown 并等待进程退出（无超时；限时升级交给 TerminationCoordinator）。
    func shutdown() async {
        await sendShutdownRequest()
        await waitForExit()
    }

    /// 等待 bridge 进程退出（已退出则立即返回）。
    func waitForExit() async {
        let token = UUID()
        await withTaskCancellationHandler {
            await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
                lock.lock()
                if terminationStatus != nil {
                    lock.unlock()
                    continuation.resume()
                    return
                }
                exitWaiters[token] = continuation
                lock.unlock()
            }
        } onCancel: { [weak self] in
            guard let self else { return }
            self.lock.lock()
            let waiter = self.exitWaiters.removeValue(forKey: token)
            self.lock.unlock()
            waiter?.resume()
        }
    }

    /// 向 bridge 进程发信号（只对自己 spawn 的进程）。
    func sendSignal(_ signal: Int32) {
        guard let pid = processIdentifier else { return }
        _ = kill(pid, signal)
    }

    // MARK: - 私有：POSIX 读循环

    private func startReader(
        fileDescriptor: Int32,
        onLine: @escaping (String) -> Void,
        onEnd: @escaping () -> Void
    ) {
        Thread.detachNewThread {
            var buffer = Data()
            var chunk = [UInt8](repeating: 0, count: 4096)
            while true {
                let count = read(fileDescriptor, &chunk, chunk.count)
                if count < 0 {
                    if errno == EINTR {
                        continue
                    }
                    break
                }
                if count == 0 {
                    break
                }
                buffer.append(contentsOf: chunk[0..<count])
                while let newlineIndex = buffer.firstIndex(of: 0x0A) {
                    let lineData = buffer.subdata(in: buffer.startIndex..<newlineIndex)
                    buffer.removeSubrange(buffer.startIndex...newlineIndex)
                    onLine(String(decoding: lineData, as: UTF8.self))
                }
            }
            if !buffer.isEmpty {
                onLine(String(decoding: buffer, as: UTF8.self))
            }
            onEnd()
        }
    }

    private func handleLine(_ line: String) {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }

        let message: BridgeMessage
        do {
            message = try NDJSONCodec.decodeLine(trimmed)
        } catch {
            emit(.log(LogEvent(
                stream: .stderr,
                source: .bridge,
                text: "[bridge] 无法解析响应行: \(trimmed)"
            )))
            return
        }

        switch message {
        case .result(let result):
            if result.ok {
                finishPending(id: result.id, with: .success(result.data ?? .null))
            } else {
                let body = result.error
                    ?? BridgeErrorBody(code: "unknown", message: "bridge 返回失败但未提供错误信息")
                finishPending(id: result.id, with: .failure(BridgeRequestError(code: body.code, message: body.message)))
            }
        case .event(let event):
            emit(event)
        }
    }

    private func finishPending(id: Int, with result: Result<JSONValue, Error>) {
        lock.lock()
        let continuation = pending.removeValue(forKey: id)
        lock.unlock()
        guard let continuation else {
            if case .success = result {
                emit(.log(LogEvent(
                    stream: .stderr,
                    source: .bridge,
                    text: "[bridge] 收到无法匹配请求 id=\(id) 的响应"
                )))
            }
            return
        }
        continuation.resume(with: result)
    }

    private func handleStdoutEOF() {
        // stdout 读尽（通常伴随进程退出）：让所有挂起请求结束，避免永久悬挂。
        lock.lock()
        let pendings = pending
        pending = [:]
        lock.unlock()
        for (_, continuation) in pendings {
            continuation.resume(throwing: BridgeClientError.processExited)
        }
    }

    private func handleProcessExit(status: Int32) {
        lock.lock()
        guard terminationStatus == nil else {
            lock.unlock()
            return
        }
        terminationStatus = status
        let waiters = exitWaiters
        exitWaiters = [:]
        lock.unlock()

        for (_, waiter) in waiters {
            waiter.resume()
        }
        emit(.log(LogEvent(
            stream: .stderr,
            source: .bridge,
            text: "[bridge] 进程已退出 (status=\(status))"
        )))
        onExit?(status)
    }

    // MARK: - 私有：POSIX 写

    private func writeStdin(_ data: Data) throws {
        lock.lock()
        let running = didStart && terminationStatus == nil
        lock.unlock()
        guard running else {
            throw BridgeClientError.notRunning
        }

        // 串行化写入，避免并发请求交错写管道；不用状态锁，避免读线程被长时间阻塞。
        writeLock.lock()
        defer { writeLock.unlock() }

        let fileDescriptor = stdinPipe.fileHandleForWriting.fileDescriptor
        var writeResult: Result<Void, Error> = .success(())
        data.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            guard let base = raw.baseAddress else { return }
            var offset = 0
            while offset < raw.count {
                let count = write(fileDescriptor, base.advanced(by: offset), raw.count - offset)
                if count < 0 {
                    if errno == EINTR {
                        continue
                    }
                    writeResult = .failure(BridgeClientError.brokenPipe)
                    return
                }
                if count == 0 {
                    writeResult = .failure(BridgeClientError.brokenPipe)
                    return
                }
                offset += count
            }
        }
        try writeResult.get()
    }

    private func emit(_ event: BridgeEvent) {
        onEvent?(event)
        eventContinuation.yield(event)
    }
}
