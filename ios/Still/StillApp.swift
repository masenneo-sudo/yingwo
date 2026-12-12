import PhotosUI
import SwiftUI

let ink = Color(red: 0.075, green: 0.225, blue: 0.205)
let paper = Color(red: 0.976, green: 0.968, blue: 0.948)
let muted = Color(red: 0.35, green: 0.39, blue: 0.36)

@main struct StillApp: App {
  @State private var studio = Studio()
  @Environment(\.scenePhase) private var phase
  var body: some Scene {
    WindowGroup {
      @Bindable var model = studio
      ZStack {
        paper.ignoresSafeArea()
        if studio.account != nil {
          TabView(selection: $model.tab) {
            NavigationStack {
              Home()
                .navigationDestination(isPresented: $model.creating) { Editor() }
            }.tabItem { Label("创作", systemImage: "camera.aperture") }.tag(0)
            Library().tabItem { Label("作品", systemImage: "square.grid.2x2") }.tag(1)
            Personal().tabItem { Label("我的", systemImage: "person") }.tag(2)
          }
        } else if studio.ready {
          Login()
        } else {
          VStack(spacing: 24) {
            Wordmark()
            if !studio.busy {
              Text("尚未连接到工作室").foregroundStyle(muted)
              Button("重新连接") { studio.run { try await studio.connect() } }
            }
          }
        }
        if studio.busy {
          Color.black.opacity(0.15).ignoresSafeArea()
          ProgressView().padding(25).background(
            .regularMaterial, in: RoundedRectangle(cornerRadius: 22))
        }
      }
      .tint(ink).foregroundStyle(ink)
      .task { studio.run { try await studio.connect() } }
      .task(id: phase) {
        guard phase == .active else { return }
        while !Task.isCancelled {
          if studio.account != nil && !studio.busy { try? await studio.refresh() }
          try? await Task.sleep(for: .seconds(studio.shoots.contains(where: \.pending) ? 2 : 15))
        }
      }
      .sheet(isPresented: $model.profileSheet) { ProfileEditor() }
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
    }.frame(maxWidth: .infinity).frame(height: 56).foregroundStyle(.white).background(
      ink, in: Capsule())
  }
}

struct Home: View {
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
              studio.tab = 2
            } label: {
              Label("\(studio.account?.credits ?? 0) 张", systemImage: "photo.stack")
                .font(.subheadline.weight(.medium)).padding(.horizontal, 14).padding(.vertical, 9)
                .background(ink.opacity(0.07), in: Capsule())
            }
          }.padding(.top, 10).padding(.bottom, 22)
          Button {
            studio.compose(reference: UIImage(resource: .editorial), sample: true)
          } label: {
            ZStack(alignment: .bottomLeading) {
              Image(uiImage: UIImage(resource: .editorial)).renderingMode(.original).resizable()
                .scaledToFill()
                .frame(
                  width: max(1, g.size.width - 40),
                  height: max(330, min(g.size.height - 296, (g.size.width - 40) * 1.29)),
                  alignment: .center
                ).clipped()
              LinearGradient(
                colors: [.clear, .black.opacity(0.06), .black.opacity(0.73)], startPoint: .center,
                endPoint: .bottom)
              VStack(alignment: .leading, spacing: 10) {
                Text("01    /    GOLDEN HOUR").font(
                  .system(size: 11, weight: .semibold, design: .serif)
                ).tracking(2)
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
            }.clipShape(RoundedRectangle(cornerRadius: 26))
          }.buttonStyle(.plain).accessibilityIdentifier("sample")
          HStack(alignment: .firstTextBaseline) {
            Text("拍自己的同款").font(.title3.weight(.semibold))
            Spacer()
            Button("手动描述") { studio.compose(reference: nil, sample: false) }.font(.subheadline)
              .underline()
          }.padding(.top, 24)
          Text("选一张喜欢的照片，借鉴穿搭、动作和光线。").font(.subheadline).foregroundStyle(muted).padding(.top, 7)
          PhotosPicker(selection: $photo, matching: .images) {
            Primary("从相册选择参考图", "photo.on.rectangle.angled")
          }.padding(.top, 18)
            .onChange(of: photo) { _, item in
              guard let item else { return }
              studio.run {
                let image = try await loadPhoto(item)
                studio.compose(reference: image, sample: false)
                photo = nil
              }
            }
        }.padding(.horizontal, 20).padding(.bottom, 24)
      }
    }.background(paper).toolbar(.hidden, for: .navigationBar)
  }
}

struct Login: View {
  @Environment(Studio.self) private var studio
  @State private var email = ""
  @State private var invite = ""
  @State private var code = ""
  @State private var sent = false
  var body: some View {
    VStack(alignment: .leading, spacing: 18) {
      Wordmark().padding(.bottom, 14)
      Text("进入私人工作室").font(.title.bold())
      TextField("邮箱地址", text: $email).keyboardType(.emailAddress).textInputAutocapitalization(
        .never)
      if studio.manualCodes {
        Text("内测期间，请使用管理员为你的邮箱签发的 8 位登录码。首次登录还需要邀请码。").font(.footnote).foregroundStyle(muted)
      }
      if sent || studio.manualCodes {
        TextField(studio.manualCodes ? "一次性登录码" : "邮箱验证码", text: $code).textContentType(
          .oneTimeCode
        ).keyboardType(.numberPad)
        TextField("邀请码（首次登录）", text: $invite).textInputAutocapitalization(.never)
        if !studio.manualCodes { Button("重新获取验证码") { sent = false } }
      }
      Button {
        studio.run {
          if sent || studio.manualCodes {
            guard !code.isEmpty else { throw ServiceError("请输入登录码") }
            try await studio.login(["email": email, "invite": invite, "code": code])
          } else {
            let _: OK = try await studio.json("sessions", "POST", ["email": email])
            sent = true
          }
        }
      } label: {
        Primary((sent || studio.manualCodes) ? "登录" : "获取验证码")
      }
      if studio.preview {
        Button("进入本地演示") { studio.run { try await studio.login(["preview": true]) } }
      }
    }.textFieldStyle(.roundedBorder).padding(28)
  }
}
