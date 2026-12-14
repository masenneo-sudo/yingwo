import PhotosUI
import SwiftUI

let ink = Color(red: 0.075, green: 0.225, blue: 0.205)
let paper = Color(red: 0.976, green: 0.968, blue: 0.948)
let muted = Color(red: 0.35, green: 0.39, blue: 0.36)

@main struct StillApp: App {
  @State private var studio = Studio()
  @Namespace private var transition
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  @Environment(\.scenePhase) private var phase
  var body: some Scene {
    WindowGroup {
      @Bindable var model = studio
      ZStack {
        paper.ignoresSafeArea()
        if studio.account != nil {
          TabView(selection: $model.tab) {
            NavigationStack {
              Home(transition: transition)
                .navigationDestination(isPresented: $model.creating) {
                  if #available(iOS 18.0, *), studio.sample && !reduceMotion {
                    Editor().navigationTransition(.zoom(sourceID: "sample", in: transition))
                  } else {
                    Editor()
                  }
                }
            }.tabItem { Label("创作", systemImage: "camera.aperture") }.tag(0)
            Library().tabItem { Label("作品", systemImage: "square.grid.2x2") }.tag(1)
            Personal().tabItem { Label("我的", systemImage: "person") }.tag(2)
          }
        } else if studio.ready {
          Login()
        } else {
          VStack(spacing: 24) {
            Wordmark()
            if studio.busy {
              ProgressView("正在连接工作室").tint(ink).foregroundStyle(muted)
            } else {
              Text("尚未连接到工作室").foregroundStyle(muted)
              Button("重新连接") { studio.run { try? await studio.connect() } }
            }
          }
        }
        if studio.busy && (studio.ready || studio.account != nil) {
          Color.black.opacity(0.15).ignoresSafeArea()
          ProgressView().padding(25).background(
            .regularMaterial, in: RoundedRectangle(cornerRadius: 22))
        }
      }
      .tint(ink)
      .task { studio.run { try? await studio.connect() } }
      .task(id: phase) {
        guard phase == .active else { return }
        while !Task.isCancelled {
          if studio.account != nil && !studio.busy { try? await studio.refresh() }
          try? await Task.sleep(for: .seconds(studio.shoots.contains(where: \.pending) ? 2 : 15))
        }
      }
      .sheet(isPresented: $model.profileSheet) { ProfileEditor().tint(ink) }
      .sheet(isPresented: $model.showCredits) { Credits().tint(ink) }
      .alert(
        "映时",
        isPresented: Binding(get: { studio.alert != nil }, set: { if !$0 { studio.alert = nil } })
      ) {
        Button("知道了", role: .cancel) {}
      } message: {
        Text(studio.alert ?? "")
      }
      .environment(studio)
    }
  }
}

struct Wordmark: View {
  var body: some View {
    HStack(spacing: 9) {
      Image(systemName: "camera.aperture").font(.system(size: 26, weight: .medium))
      Text("映时").font(.system(size: 25, weight: .semibold, design: .serif)).tracking(2)
      Text("STILL").font(.system(size: 11, weight: .semibold, design: .serif)).tracking(3).padding(
        .top, 6)
    }.foregroundStyle(ink)
  }
}

struct Primary: View {
  var title: String
  var symbol: String
  nonisolated init(_ title: String, _ symbol: String = "arrow.right") {
    self.title = title
    self.symbol = symbol
  }
  var body: some View {
    HStack(spacing: 10) {
      Image(systemName: symbol)
      Text(title).fontWeight(.semibold)
    }.frame(maxWidth: .infinity).padding(.vertical, 12).frame(minHeight: 52).foregroundStyle(.white)
      .background(
        ink, in: Capsule())
  }
}

struct Home: View {
  let transition: Namespace.ID
  @Environment(Studio.self) private var studio
  @State private var photo: PhotosPickerItem?
  var body: some View {
    GeometryReader { g in
      ScrollView {
        VStack(alignment: .leading, spacing: 0) {
          HStack {
            Wordmark()
            Spacer()
            Button {
              studio.showCredits = true
            } label: {
              Text(studio.balance)
                .font(.subheadline.weight(.medium)).padding(.horizontal, 14).padding(.vertical, 9)
                .background(ink.opacity(0.07), in: Capsule())
            }
          }.padding(.top, 8).padding(.bottom, 16)
          Button {
            studio.compose(reference: UIImage(resource: .editorial), sample: true)
          } label: {
            ZStack(alignment: .bottomLeading) {
              Image(uiImage: UIImage(resource: .editorial)).renderingMode(.original).resizable()
                .scaledToFill()
                .frame(
                  width: max(1, g.size.width - 40),
                  height: max(254, min(g.size.height - 258, (g.size.width - 40) * 1.29)),
                  alignment: .center
                ).clipped()
              LinearGradient(
                colors: [.clear, .black.opacity(0.06), .black.opacity(0.73)], startPoint: .center,
                endPoint: .bottom)
              VStack(alignment: .leading, spacing: 10) {
                Text("书店的午后").font(.system(size: 32, weight: .medium, design: .serif)).tracking(1)
                HStack {
                  Text("风衣街拍  ·  暖调胶片").font(.subheadline)
                  Spacer()
                  Text("拍同款").font(.subheadline.weight(.medium))
                  Image(systemName: "arrow.up.right").font(.subheadline)
                }
              }.padding(22).foregroundStyle(.white)
            }
            .overlay(alignment: .topLeading) {
              Text(studio.demo ? "演示样片" : "本期灵感").font(.caption.weight(.medium)).foregroundStyle(
                .white
              )
              .padding(.horizontal, 12).padding(.vertical, 7).background(
                .black.opacity(0.38), in: Capsule()
              ).padding(16)
            }.clipShape(RoundedRectangle(cornerRadius: 22))
          }.buttonStyle(.plain).accessibilityIdentifier("sample")
            .sampleTransition(transition)
          if studio.canResume {
            Button {
              studio.creating = true
            } label: {
              Primary("查看待确认任务", "clock")
            }
          } else {
            PhotosPicker(selection: $photo, matching: .images) {
              Primary("选择参考图", "photo.on.rectangle.angled")
            }.padding(.top, 18)
              .onChange(of: photo) { _, item in
                guard let item else { return }
                studio.run {
                  let image = try await loadPhoto(item)
                  studio.compose(reference: image, sample: false)
                  photo = nil
                }
              }
            Button("手动描述") { studio.compose(reference: nil, sample: false) }
              .font(.subheadline.weight(.medium)).frame(maxWidth: .infinity, minHeight: 48)
          }
        }.padding(.horizontal, 20).padding(.bottom, 8)
      }
    }.background(paper).toolbar(.hidden, for: .navigationBar)
  }
}

extension View {
  @ViewBuilder func sampleTransition(_ space: Namespace.ID, id: String = "sample") -> some View {
    if #available(iOS 18.0, *) { matchedTransitionSource(id: id, in: space) } else { self }
  }
}

struct Login: View {
  @Environment(Studio.self) private var studio
  @State private var email = ""
  @State private var invite = ""
  @State private var code = ""
  @State private var sent = false
  @State private var first = false
  @State private var error = ""
  @FocusState private var focus: String?
  var needsCode: Bool { sent || studio.manualCodes }
  var body: some View {
    GeometryReader { g in
      ScrollView {
        VStack(alignment: .leading, spacing: 18) {
          Wordmark().padding(.bottom, 14)
          Text("进入私人工作室").font(.title2.bold())
          Text(studio.manualCodes ? "邀请人会为你的邮箱签发 8 位登录码，10 分钟内有效。" : "用受邀邮箱登录，验证码在 10 分钟内有效。").font(
            .subheadline
          ).foregroundStyle(muted)
          field("邮箱", "name@example.com", $email, "email")
            .onChange(of: email) {
              sent = false
              code = ""
              error = ""
            }
          if needsCode {
            field(
              studio.manualCodes ? "一次性登录码" : "邮箱验证码", studio.manualCodes ? "8 位数字" : "6 位数字",
              $code, "code")
            if !studio.manualCodes {
              Button("重新获取验证码") {
                sent = false
                code = ""
              }
            }
            Toggle("首次激活邀请", isOn: $first).font(.subheadline)
            if first { field("邀请码", "邀请人提供的邀请码", $invite, "invite") }
          }
          if !error.isEmpty {
            Text(error).font(.footnote).foregroundStyle(.red).accessibilityAddTraits(.isStaticText)
          }
          Button(action: submit) { Primary(needsCode ? "登录" : "获取验证码") }
          if studio.preview {
            Button("进入本地演示") { studio.run { try await studio.login(["preview": true]) } }
          }
        }.padding(26).frame(minHeight: g.size.height)
      }.scrollDismissesKeyboard(.interactively)
    }
  }
  func field(_ name: String, _ hint: String, _ value: Binding<String>, _ key: String) -> some View {
    VStack(alignment: .leading, spacing: 6) {
      Text(name).font(.subheadline.weight(.medium))
      TextField(hint, text: value).accessibilityLabel(name).focused($focus, equals: key)
        .textInputAutocapitalization(.never).autocorrectionDisabled()
        .keyboardType(key == "email" ? .emailAddress : key == "code" ? .numberPad : .default)
        .textContentType(key == "code" ? .oneTimeCode : key == "email" ? .emailAddress : nil)
        .padding(14).background(.white, in: RoundedRectangle(cornerRadius: 12))
    }
  }
  func submit() {
    error = ""
    guard email.contains("@") else {
      error = "请填写受邀邮箱"
      focus = "email"
      return
    }
    if needsCode && code.isEmpty {
      error = "请输入登录码"
      focus = "code"
      return
    }
    if needsCode && first && invite.isEmpty {
      error = "请填写邀请码"
      focus = "invite"
      return
    }
    focus = nil
    studio.run {
      do {
        if needsCode {
          try await studio.login(["email": email, "invite": first ? invite : "", "code": code])
        } else {
          let _: OK = try await studio.json("sessions", "POST", ["email": email])
          sent = true
          focus = "code"
        }
      } catch {
        self.error = error.localizedDescription
        if self.error.contains("邀请") {
          first = true
          focus = "invite"
        } else {
          focus = needsCode ? "code" : "email"
        }
      }
    }
  }
}
struct Credits: View {
  @Environment(Studio.self) private var studio
  @Environment(\.dismiss) private var dismiss
  var body: some View {
    NavigationStack {
      List {
        Section {
          Text("\(studio.account?.credits ?? 0) 张").font(.largeTitle.bold())
          Text("每组预占 2 张，失败按张返还。").foregroundStyle(muted)
        }
        Section("最近的额度变动") {
          if let items = studio.account?.movements, !items.isEmpty {
            ForEach(items) { item in
              HStack {
                VStack(alignment: .leading) {
                  Text(item.reason)
                  Text(studioDate(item.created)).font(.caption).foregroundStyle(muted)
                }
                Spacer()
                Text("\(item.delta>0 ? "+" : "")\(item.delta) 张").monospacedDigit()
              }
            }
          } else {
            Text("暂无记录").foregroundStyle(muted)
          }
        }
      }.scrollContentBackground(.hidden).background(paper).navigationTitle("可用额度")
        .toolbar { Button("完成") { dismiss() } }
    }
  }
}

func studioDate(_ stamp: String) -> String {
  let parser = ISO8601DateFormatter()
  parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
  guard let date = parser.date(from: stamp) ?? ISO8601DateFormatter().date(from: stamp) else {
    return String(stamp.prefix(10))
  }
  return date.formatted(date: .abbreviated, time: .shortened)
}
