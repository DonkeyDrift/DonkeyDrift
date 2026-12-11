import Foundation

// MARK: - 错误

struct BridgeErrorBody: Codable, Equatable {
    let code: String
    let message: String
}

/// bridge 返回 `ok: false` 时抛出（带协议 error.code / message）。
struct BridgeRequestError: Error, Equatable {
    let code: String
    let message: String
}

/// 传输层错误（spawn 失败、管道断裂、进程退出等）。
enum BridgeClientError: Error, Equatable {
    case notRunning
    case spawnFailed(String)
    case brokenPipe
    case processExited
}

// MARK: - 请求

struct BridgeRequest: Encodable, Equatable {
    let id: Int
    let op: String
    let params: JSONValue
}

// MARK: - 结果

struct BridgeResult: Equatable {
    let id: Int
    let ok: Bool
    let data: JSONValue?
    let error: BridgeErrorBody?
}

// MARK: - 事件

enum LogStream: String, Codable, Equatable {
    case stdout
    case stderr
}

enum LogSource: String, Codable, Equatable {
    case car
    case web
    case task
    case bridge
}

enum ProcExitSource: String, Codable, Equatable {
    case car
    case web
    case task
}

enum StatusDomain: String, Codable, Equatable {
    case drive
    case web
    case task
}

struct LogEvent: Equatable {
    let stream: LogStream
    let source: LogSource
    let text: String
}

struct StatusEvent: Equatable {
    let domain: StatusDomain
    let data: JSONValue
}

struct ProcExitEvent: Equatable {
    let source: ProcExitSource
    let code: Int?
    let signal: Int?
}

enum BridgeEvent: Equatable {
    case log(LogEvent)
    case status(StatusEvent)
    case procExit(ProcExitEvent)
}

// MARK: - 消息封套

enum BridgeMessage: Equatable {
    case result(BridgeResult)
    case event(BridgeEvent)
}

extension BridgeMessage: Decodable {
    private enum EnvelopeKeys: String, CodingKey {
        case type
        case event
    }

    init(from decoder: Decoder) throws {
        let envelope = try decoder.container(keyedBy: EnvelopeKeys.self)
        let type = try envelope.decode(String.self, forKey: .type)
        switch type {
        case "result":
            self = .result(try BridgeResult(from: decoder))
        case "event":
            let eventName = try envelope.decode(String.self, forKey: .event)
            switch eventName {
            case "log":
                self = .event(.log(try LogEventPayload(from: decoder).event))
            case "status":
                self = .event(.status(try StatusEventPayload(from: decoder).event))
            case "proc_exit":
                self = .event(.procExit(try ProcExitEventPayload(from: decoder).event))
            default:
                throw DecodingError.dataCorruptedError(
                    forKey: .event,
                    in: envelope,
                    debugDescription: "未知事件类型: \(eventName)"
                )
            }
        default:
            throw DecodingError.dataCorruptedError(
                forKey: .type,
                in: envelope,
                debugDescription: "未知消息类型: \(type)"
            )
        }
    }
}

extension BridgeMessage: Encodable {
    func encode(to encoder: Encoder) throws {
        switch self {
        case .result(let result):
            try result.encode(to: encoder)
        case .event(let event):
            switch event {
            case .log(let payload):
                try LogEventPayload(event: payload).encode(to: encoder)
            case .status(let payload):
                try StatusEventPayload(event: payload).encode(to: encoder)
            case .procExit(let payload):
                try ProcExitEventPayload(event: payload).encode(to: encoder)
            }
        }
    }
}

extension BridgeResult: Codable {
    private enum CodingKeys: String, CodingKey {
        case id
        case type
        case ok
        case data
        case error
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        let type = try container.decode(String.self, forKey: .type)
        guard type == "result" else {
            throw DecodingError.dataCorruptedError(
                forKey: .type,
                in: container,
                debugDescription: "期望 type=result，实际 \(type)"
            )
        }
        ok = try container.decode(Bool.self, forKey: .ok)
        data = try container.decodeIfPresent(JSONValue.self, forKey: .data)
        error = try container.decodeIfPresent(BridgeErrorBody.self, forKey: .error)
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(id, forKey: .id)
        try container.encode("result", forKey: .type)
        try container.encode(ok, forKey: .ok)
        try container.encodeIfPresent(data, forKey: .data)
        try container.encodeIfPresent(error, forKey: .error)
    }
}

private struct LogEventPayload: Codable {
    static let eventName = "log"

    var stream: LogStream
    var source: LogSource
    var text: String

    var event: LogEvent {
        LogEvent(stream: stream, source: source, text: text)
    }

    private enum CodingKeys: String, CodingKey {
        case type
        case event
        case stream
        case source
        case text
    }

    init(event: LogEvent) {
        stream = event.stream
        source = event.source
        text = event.text
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        try Self.checkEnvelope(container)
        stream = try container.decode(LogStream.self, forKey: .stream)
        source = try container.decode(LogSource.self, forKey: .source)
        text = try container.decode(String.self, forKey: .text)
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode("event", forKey: .type)
        try container.encode(Self.eventName, forKey: .event)
        try container.encode(stream, forKey: .stream)
        try container.encode(source, forKey: .source)
        try container.encode(text, forKey: .text)
    }

    private static func checkEnvelope(_ container: KeyedDecodingContainer<CodingKeys>) throws {
        let type = try container.decode(String.self, forKey: .type)
        let name = try container.decode(String.self, forKey: .event)
        guard type == "event", name == eventName else {
            throw DecodingError.dataCorruptedError(
                forKey: .event,
                in: container,
                debugDescription: "事件封套不匹配"
            )
        }
    }
}

private struct StatusEventPayload: Codable {
    static let eventName = "status"

    var domain: StatusDomain
    var data: JSONValue

    var event: StatusEvent {
        StatusEvent(domain: domain, data: data)
    }

    private enum CodingKeys: String, CodingKey {
        case type
        case event
        case domain
        case data
    }

    init(event: StatusEvent) {
        domain = event.domain
        data = event.data
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let type = try container.decode(String.self, forKey: .type)
        let name = try container.decode(String.self, forKey: .event)
        guard type == "event", name == Self.eventName else {
            throw DecodingError.dataCorruptedError(
                forKey: .event,
                in: container,
                debugDescription: "事件封套不匹配"
            )
        }
        domain = try container.decode(StatusDomain.self, forKey: .domain)
        data = try container.decode(JSONValue.self, forKey: .data)
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode("event", forKey: .type)
        try container.encode(Self.eventName, forKey: .event)
        try container.encode(domain, forKey: .domain)
        try container.encode(data, forKey: .data)
    }
}

private struct ProcExitEventPayload: Codable {
    static let eventName = "proc_exit"

    var source: ProcExitSource
    var code: Int?
    var signal: Int?

    var event: ProcExitEvent {
        ProcExitEvent(source: source, code: code, signal: signal)
    }

    private enum CodingKeys: String, CodingKey {
        case type
        case event
        case source
        case code
        case signal
    }

    init(event: ProcExitEvent) {
        source = event.source
        code = event.code
        signal = event.signal
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let type = try container.decode(String.self, forKey: .type)
        let name = try container.decode(String.self, forKey: .event)
        guard type == "event", name == Self.eventName else {
            throw DecodingError.dataCorruptedError(
                forKey: .event,
                in: container,
                debugDescription: "事件封套不匹配"
            )
        }
        source = try container.decode(ProcExitSource.self, forKey: .source)
        code = try container.decodeIfPresent(Int.self, forKey: .code)
        signal = try container.decodeIfPresent(Int.self, forKey: .signal)
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode("event", forKey: .type)
        try container.encode(Self.eventName, forKey: .event)
        try container.encode(source, forKey: .source)
        if let code {
            try container.encode(code, forKey: .code)
        } else {
            try container.encodeNil(forKey: .code)
        }
        if let signal {
            try container.encode(signal, forKey: .signal)
        } else {
            try container.encodeNil(forKey: .signal)
        }
    }
}

// MARK: - NDJSON 编解码

enum NDJSONCodec {
    /// 编码请求为一行 JSON（含行末 \n）。
    static func encodeRequestLine(_ request: BridgeRequest) throws -> Data {
        var data = try JSONEncoder().encode(request)
        data.append(0x0A)
        return data
    }

    /// 编码消息（结果/事件）为一行 JSON（含行末 \n）。
    static func encodeLine(_ message: BridgeMessage) throws -> Data {
        var data = try JSONEncoder().encode(message)
        data.append(0x0A)
        return data
    }

    /// 解码一行 JSON（不含行末 \n）为消息。
    static func decodeLine(_ line: Data) throws -> BridgeMessage {
        try JSONDecoder().decode(BridgeMessage.self, from: line)
    }

    /// 解码一行 JSON 文本（不含行末 \n）。
    static func decodeLine(_ line: String) throws -> BridgeMessage {
        try decodeLine(Data(line.utf8))
    }
}

// MARK: - 请求参数构造（preview / run 共用）

enum BridgeOps {
    /// preview / run 的 params：{"id": "<item id>", "params": {...}}
    static func itemParams(itemId: String, values: [String: String]) -> JSONValue {
        .object([
            "id": .string(itemId),
            "params": .object(values.mapValues { .string($0) }),
        ])
    }
}
