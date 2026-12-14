import Security
import SwiftUI

struct RelayInfo: Decodable {
  let recipient, version, model: String
  let canAnalyze: Bool
  let maxImages: Int
}

struct Movement: Decodable, Identifiable {
  let id, delta: Int
  let reason, created: String
}
struct Account: Decodable {
  var movements: [Movement]?
  var relay: RelayInfo?
  var credits: Int
  var email: String
  var mode: String
  var profiles: [Portrait]
}

struct Portrait: Codable, Identifiable {
  let id: String
  let role: String
}

struct Frame: Decodable, Identifiable {
  let id, state, feedback: String
  var pending: Bool { ["queued", "running", "checking"].contains(state) }
  var label: String {
    [
      "queued": "排队中", "running": "正在出片", "checking": "结果确认中", "failed": "失败 · 已返还",
      "cancelled": "已取消", "deleted": "已删除",
    ][state] ?? "已完成"
  }
}

struct Shoot: Decodable, Identifiable {
  let id, mode, created, crop, edit: String
  let style: [String: String]
  let frames: [Frame]
  var pending: Bool { frames.contains(where: \.pending) }
}

struct ServiceError: LocalizedError {
  var message: String
  var errorDescription: String? { message }
  init(_ message: String) { self.message = message }
}

struct SessionReply: Decodable { let token: String }
struct Status: Decodable {
  let mode: String
  let preview: Bool
  let manual_codes: Bool?
}
struct OK: Decodable {}

@MainActor
enum SecureSession {
  static func query(_ service: String) -> [String: Any] {
    [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: "studio.still." + service, kSecAttrAccount as String: "account",
    ]
  }
  static func read(_ service: String) -> String? {
    var q = query(service)
    q[kSecReturnData as String] = true
    var result: CFTypeRef?
    guard SecItemCopyMatching(q as CFDictionary, &result) == errSecSuccess,
      let data = result as? Data
    else { return nil }
    return String(data: data, encoding: .utf8)
  }
  static func write(_ value: String?, service: String) throws {
    var q = query(service)
    SecItemDelete(q as CFDictionary)
    guard let value else { return }
    q[kSecValueData as String] = Data(value.utf8)
    q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
    guard SecItemAdd(q as CFDictionary, nil) == errSecSuccess else {
      throw ServiceError("无法安全保存登录凭据")
    }
  }
}

@Observable @MainActor
final class Studio {
  #if DEBUG && targetEnvironment(simulator)
    let base = ProcessInfo.processInfo.environment["STILL_API"] ?? "http://127.0.0.1:8765/v1/"
  #else
    let base = ProcessInfo.processInfo.environment["STILL_API"] ?? "https://pic.groux.space/v1/"
  #endif
  var manualCodes = false
  private let client = URLSession(configuration: .ephemeral)
  private var token: String?
  var account: Account?
  var shoots: [Shoot] = []
  var alert: String?
  var busy = false
  var tab = 0
  var ready = false
  var preview = false
  var profileSheet = false
  var profileRole = "face"
  var showCredits = false
  var newShoot: String?
  var suggestions = [String: String]()
  var touched = Set<String>()
  var reused = false
  func openProfile(_ role: String = "face") {
    profileRole = role
    profileSheet = true
  }
  var usedRoles: [String] {
    demo
      ? []
      : Array(["face", "body", "left", "right", "side"].filter(roles.contains).prefix(maxImages))
  }
  var missingRole: String? {
    if demo { return nil }
    if !roles.contains("face") { return "face" }
    return full && !roles.contains("body") ? "body" : nil
  }
  var balance: String {
    let n = account?.credits ?? 0
    return n < 2 ? "剩余 \(n) 张" : "可生成 \(n/2) 组" + (n % 2 == 1 ? " + 1 张" : "")
  }
  func reuse(_ shoot: Shoot) {
    compose(reference: nil, sample: false)
    guard !canResume else { return }
    reused = true
    style = shoot.style
    selected = Set(style.keys)
    full = shoot.crop == "full"
    edit = shoot.edit
  }
  var reference: UIImage?
  var photos = [String: UIImage]()
  var remember = false
  var full = false
  var style = [String: String]()
  var selected = Set<String>()
  var edit = ""
  var creating = false
  var sample = false
  // A lost response must replay the identical request, including single-use profile IDs.
  private var pendingRequest: [String: Any]?
  var canResume: Bool { pendingRequest != nil }
  var demo: Bool { account?.mode == "demo" }
  var google: Bool { account?.mode == "gemini" }
  var relay: RelayInfo? { account?.relay }
  var maxImages: Int { relay?.maxImages ?? (google ? 4 : 5) }
  var recipient: String {
    if let relay { return "第三方中转站 " + relay.recipient }
    return google ? "Google Gemini" : "OpenAI"
  }
  var disclosure: String {
    if relay != nil { return "中转站可能转交上游模型服务商处理，留存规则由各服务商决定。" }
    return google
      ? "Google 可能为安全审核暂存请求与结果。"
      : "服务商安全日志一般留存至 30 天，特殊情况可能更久。"
  }
  var consent: String {
    if let relay { return relay.version }
    return google ? "v2-gemini" : "v1-" + (account?.mode ?? "")
  }
  var activeStyle: [String: String] {
    style.filter {
      selected.contains($0.key) && !$0.value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
  }

  func request(
    _ path: String, method: String = "GET", body: [String: Any]? = nil, photo: UIImage? = nil
  ) async throws -> Data {
    guard let url = URL(string: base + path),
      url.scheme == "https"
        || (url.scheme == "http" && ["127.0.0.1", "localhost"].contains(url.host))
    else { throw ServiceError("服务地址必须使用 HTTPS") }
    var req = URLRequest(url: url, timeoutInterval: 200)
    req.httpMethod = method
    if let token { req.setValue("Token " + token, forHTTPHeaderField: "Authorization") }
    if method == "DELETE" { req.setValue("delete", forHTTPHeaderField: "X-Confirm") }
    if let photo {
      guard let bytes = photo.jpegData(compressionQuality: 0.91) else {
        throw ServiceError("照片无法读取")
      }
      let part = UUID().uuidString
      req.setValue("multipart/form-data; boundary=\(part)", forHTTPHeaderField: "Content-Type")
      var data = Data()
      for (key, value) in body ?? [:] {
        data.append(
          Data(
            "--\(part)\r\nContent-Disposition: form-data; name=\"\(key)\"\r\n\r\n\(value)\r\n".utf8)
        )
      }
      data.append(
        Data(
          "--\(part)\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"image.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n"
            .utf8))
      data.append(bytes)
      data.append(Data("\r\n--\(part)--\r\n".utf8))
      req.httpBody = data
    } else if let body {
      req.setValue("application/json", forHTTPHeaderField: "Content-Type")
      req.httpBody = try JSONSerialization.data(withJSONObject: body)
    }
    let (data, response) = try await client.data(for: req)
    guard let http = response as? HTTPURLResponse else { throw ServiceError("服务无响应") }
    if http.statusCode == 401 { reset() }
    guard (200...299).contains(http.statusCode) else {
      let error = try? JSONSerialization.jsonObject(with: data)
      let message = (error as? [String: String])?["detail"] ?? (error as? [String])?.first
      throw ServiceError(message ?? "请求失败（\(http.statusCode)），请检查输入或稍后重试")
    }
    return data
  }

  func json<T: Decodable>(
    _ path: String, _ method: String = "GET", _ body: [String: Any]? = nil, photo: UIImage? = nil
  ) async throws -> T {
    let data = try await request(path, method: method, body: body, photo: photo)
    return try JSONDecoder().decode(T.self, from: data)
  }
  func run(_ action: @MainActor @escaping () async throws -> Void) {
    guard !busy else { return }
    busy = true
    Task {
      defer { busy = false }
      do { try await action() } catch { alert = error.localizedDescription }
    }
  }
  func connect() async throws {
    let status: Status = try await json("status")
    preview = status.preview
    manualCodes = status.manual_codes ?? false
    token = SecureSession.read(base)
    if token == nil && status.preview {
      try await login(["preview": true])
    } else if token != nil {
      try await refresh()
    }
    ready = true
  }
  func login(_ fields: [String: Any]) async throws {
    let reply: SessionReply = try await json("sessions", "POST", fields)
    try SecureSession.write(reply.token, service: base)
    token = reply.token
    try await refresh()
  }
  func refresh() async throws {
    let current = token
    guard current != nil else { return }
    let user: Account = try await json("me")
    let history: [Shoot] = try await json("generations")
    guard current == token else { return }
    guard (user.mode == "relay") == (user.relay != nil) else {
      throw ServiceError("中转站信息缺失，请稍后重试")
    }
    account = user
    shoots = history
  }
  func reset() {
    try? SecureSession.write(nil, service: base)
    token = nil
    newShoot = nil
    account = nil
    suggestions = [:]
    profileSheet = false
    showCredits = false
    photos = [:]
    shoots = []
    reference = nil
    creating = false
    remember = false
    edit = ""
    pendingRequest = nil
    style = [:]
    selected = []
    ready = true
    tab = 0
  }
  func compose(reference: UIImage?, sample: Bool) {
    if canResume {
      tab = 0
      creating = true
      return
    }
    touched = []
    reused = false
    suggestions = [:]
    self.reference = reference
    self.sample = sample
    style =
      sample
      ? [
        "outfit": "焦糖色风衣、米白高领毛衣", "pose": "侧身回眸，自然微笑", "scene": "街角墨绿书店", "lighting": "日落侧光，暖调胶片",
        "framing": "平视半身，竖幅居中",
      ] : [:]
    selected = Set(style.keys)
    edit = ""
    pendingRequest = nil
    full = false
    tab = 0
    creating = true
  }
  func analyze(approved: String) async throws {
    guard approved == consent else { throw ServiceError("服务商已变更，请重新确认") }
    guard let reference else { return }
    let parsed: [String: String]
    if demo {
      parsed = [
        "outfit": "焦糖色风衣、米白高领毛衣", "pose": "侧身回眸，自然微笑", "scene": "街角墨绿书店", "lighting": "日落侧光，暖调胶片",
        "framing": "平视半身，竖幅居中",
      ]
    } else {
      parsed = try await json("analyses", "POST", ["consent": approved], photo: reference)
    }
    guard approved == consent, self.reference === reference else {
      throw ServiceError("照片或服务商已变更，请重新提取")
    }
    suggestions = [:]
    for (k, v) in parsed where !v.isEmpty {
      if touched.contains(k) || !(style[k] ?? "").isEmpty {
        if v != style[k] { suggestions[k] = v }
      } else {
        style[k] = v
        selected.insert(k)
      }
    }
  }
  var roles: Set<String> {
    Set(account?.profiles.map(\.role) ?? []).union(photos.keys)
  }
  func submit(approved: String) async throws {
    guard approved == consent,
      pendingRequest == nil || pendingRequest?["consent"] as? String == approved
    else {
      pendingRequest = nil
      throw ServiceError("服务商已变更，请重新确认")
    }
    guard demo || roles.contains("face") else { throw ServiceError("请先在「我的形象」补充正脸照") }
    guard demo || !full || roles.contains("body") else {
      throw ServiceError("请补充正面全身照，或切换为半身写真")
    }
    if pendingRequest == nil {
      var ids = Dictionary(uniqueKeysWithValues: (account?.profiles ?? []).map { ($0.role, $0.id) })
      if !demo {
        let selectedRoles = Set(usedRoles)
        ids = ids.filter { selectedRoles.contains($0.key) }
        for (role, image) in photos where selectedRoles.contains(role) {
          let uploaded: Portrait = try await json(
            "profiles", "POST",
            ["consent": approved, "role": role, "saved": remember ? "true" : "false"], photo: image)
          ids[role] = uploaded.id
        }
      }
      pendingRequest = [
        "key": UUID().uuidString,
        "profiles": approved == "v1-demo" ? [] : Array(ids.values).sorted(),
        "style": activeStyle, "crop": full ? "full" : "half", "edit": edit, "consent": approved,
      ]
    }
    do {
      let result: Shoot = try await json("generations", "POST", pendingRequest)
      newShoot = result.id
    } catch let error as ServiceError {
      pendingRequest = nil
      throw error
    } catch {
      throw ServiceError("提交结果暂不确定。可先查看作品，或重试原任务。")
    }
    pendingRequest = nil
    photos = [:]
    remember = false
    reference = nil
    creating = false
    tab = 1
    try await refresh()
  }
}
