import XCTest
@testable import DonkeyLauncher

/// NDJSON 编解码 round-trip（含事件与结果），并按协议字面量做契约解码。
final class NDJSONCodecTests: XCTestCase {

    // MARK: - 请求编码

    func testRequestLineEncoding() throws {
        let request = BridgeRequest(
            id: 7,
            op: "preview",
            params: .object(["id": .string("drive"), "params": .object([:])])
        )
        let line = try NDJSONCodec.encodeRequestLine(request)
        XCTAssertEqual(line.last, 0x0A, "请求行必须以 \\n 结尾")

        let json = try JSONSerialization.jsonObject(with: line.dropLast()) as? [String: Any]
        XCTAssertEqual(json?["id"] as? Int, 7)
        XCTAssertEqual(json?["op"] as? String, "preview")
        let params = json?["params"] as? [String: Any]
        XCTAssertEqual(params?["id"] as? String, "drive")
    }

    // MARK: - 结果 round-trip

    func testResultWithDataRoundTrip() throws {
        let result = BridgeResult(
            id: 3,
            ok: true,
            data: .object([
                "exit_code": .int(0),
                "command": .array([.string("donkey"), .string("run")]),
                "reused": .bool(false),
                "note": .null,
            ]),
            error: nil
        )
        let line = try NDJSONCodec.encodeLine(.result(result))
        let decoded = try NDJSONCodec.decodeLine(Data(line.dropLast()))
        XCTAssertEqual(decoded, .result(result))
    }

    func testResultWithErrorRoundTrip() throws {
        let result = BridgeResult(
            id: 9,
            ok: false,
            data: nil,
            error: BridgeErrorBody(code: "not_found", message: "未找到 Drifter Console")
        )
        let line = try NDJSONCodec.encodeLine(.result(result))
        let decoded = try NDJSONCodec.decodeLine(Data(line.dropLast()))
        XCTAssertEqual(decoded, .result(result))
    }

    // MARK: - 事件 round-trip

    func testLogEventRoundTrip() throws {
        let event = BridgeEvent.log(LogEvent(stream: .stderr, source: .car, text: "引擎启动"))
        let line = try NDJSONCodec.encodeLine(.event(event))
        let decoded = try NDJSONCodec.decodeLine(Data(line.dropLast()))
        XCTAssertEqual(decoded, .event(event))
    }

    func testStatusEventRoundTrip() throws {
        let event = BridgeEvent.status(StatusEvent(domain: .drive, data: .object(["url": .string("http://127.0.0.1:8000")])))
        let line = try NDJSONCodec.encodeLine(.event(event))
        let decoded = try NDJSONCodec.decodeLine(Data(line.dropLast()))
        XCTAssertEqual(decoded, .event(event))
    }

    func testProcExitEventRoundTrip() throws {
        let event = BridgeEvent.procExit(ProcExitEvent(source: .task, code: 0, signal: nil))
        let line = try NDJSONCodec.encodeLine(.event(event))
        let decoded = try NDJSONCodec.decodeLine(Data(line.dropLast()))
        XCTAssertEqual(decoded, .event(event))
    }

    // MARK: - 协议字面量契约解码

    func testDecodeSpecLiteralSuccessResult() throws {
        let raw = #"{"id": 10, "type": "result", "ok": true, "data": {"url": "http://127.0.0.1:8000", "reused": false, "web_pid": 123, "car_pid": 456, "backend_port": 8000}, "error": null}"#
        let message = try NDJSONCodec.decodeLine(raw)
        guard case .result(let result) = message else {
            return XCTFail("期望 result")
        }
        XCTAssertEqual(result.id, 10)
        XCTAssertTrue(result.ok)
        XCTAssertEqual(result.data?["url"]?.stringValue, "http://127.0.0.1:8000")
        XCTAssertEqual(result.data?["backend_port"]?.intValue, 8000)
        XCTAssertNil(result.error)
    }

    func testDecodeSpecLiteralFailureResult() throws {
        let raw = #"{"id": 15, "type": "result", "ok": false, "data": null, "error": {"code": "not_found", "message": "未找到 Drifter Console"}}"#
        let message = try NDJSONCodec.decodeLine(raw)
        guard case .result(let result) = message else {
            return XCTFail("期望 result")
        }
        XCTAssertFalse(result.ok)
        XCTAssertNil(result.data)
        XCTAssertEqual(result.error?.code, "not_found")
        XCTAssertEqual(result.error?.message, "未找到 Drifter Console")
    }

    func testDecodeSpecLiteralLogEvent() throws {
        let raw = #"{"type": "event", "event": "log", "stream": "stdout", "source": "car", "text": "车端日志"}"#
        let message = try NDJSONCodec.decodeLine(raw)
        XCTAssertEqual(
            message,
            .event(.log(LogEvent(stream: .stdout, source: .car, text: "车端日志")))
        )
    }

    func testDecodeSpecLiteralStatusEvent() throws {
        let raw = #"{"type": "event", "event": "status", "domain": "web", "data": {"pid": 42}}"#
        let message = try NDJSONCodec.decodeLine(raw)
        XCTAssertEqual(
            message,
            .event(.status(StatusEvent(domain: .web, data: .object(["pid": .int(42)]))))
        )
    }

    func testDecodeSpecLiteralProcExitEvent() throws {
        let raw = #"{"type": "event", "event": "proc_exit", "source": "web", "code": null, "signal": 15}"#
        let message = try NDJSONCodec.decodeLine(raw)
        XCTAssertEqual(
            message,
            .event(.procExit(ProcExitEvent(source: .web, code: nil, signal: 15)))
        )
    }

    // MARK: - 非法输入

    func testMalformedLineThrows() {
        XCTAssertThrowsError(try NDJSONCodec.decodeLine("这不是 JSON"))
        XCTAssertThrowsError(try NDJSONCodec.decodeLine(#"{"type": "unknown"}"#))
        XCTAssertThrowsError(try NDJSONCodec.decodeLine(#"{"type": "event", "event": "nope"}"#))
    }

    func testJSONValueIntDoubleRoundTrip() throws {
        let value = JSONValue.object(["i": .int(3), "d": .double(1.5), "s": .string("x")])
        let encoded = try JSONEncoder().encode(value)
        let decoded = try JSONDecoder().decode(JSONValue.self, from: encoded)
        XCTAssertEqual(decoded, value)
        XCTAssertEqual(decoded["i"]?.intValue, 3)
        XCTAssertEqual(decoded["d"]?.doubleValue, 1.5)
    }
}
