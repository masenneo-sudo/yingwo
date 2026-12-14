import Photos
import SwiftUI

struct Library: View {
  @Environment(Studio.self) var studio
  @Namespace private var transition
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  var body: some View {
    NavigationStack {
      ScrollViewReader { proxy in
        ScrollView {
          if studio.shoots.isEmpty {
            VStack(spacing: 16) {
              Image(systemName: "photo.stack").font(.system(size: 48, weight: .thin))
              Text("你的第一组写真").font(.title2)
              Text("作品默认保留 30 天。").foregroundStyle(muted)
              Button {
                studio.tab = 0
              } label: {
                Primary("开始创作")
              }.frame(maxWidth: 220)
            }.padding(.top, 110).foregroundStyle(ink)
          }
          LazyVStack(spacing: 28) {
            ForEach(studio.shoots) { shoot in
              group(shoot).id(shoot.id)
            }
          }.padding(20)
        }.background(paper).navigationTitle("作品").refreshable { try? await studio.refresh() }
          .task(id: studio.shoots.first?.id) {
            if let id = studio.newShoot, studio.shoots.contains(where: { $0.id == id }) {
              await Task.yield()
              proxy.scrollTo(id, anchor: .top)
              studio.newShoot = nil
            }
          }
      }
    }
  }
  func group(_ shoot: Shoot) -> some View {
    let frames = shoot.frames.filter { $0.state != "deleted" }
    let count = frames.filter { $0.state == "done" }.count
    let title =
      shoot.mode == "demo"
      ? "演示样片"
      : shoot.style["scene"] ?? shoot.style["outfit"] ?? (shoot.crop == "full" ? "全身写真" : "半身写真")
    return VStack(alignment: .leading, spacing: 12) {
      HStack {
        VStack(alignment: .leading, spacing: 5) {
          Text(title).font(.headline).lineLimit(1)
          HStack {
            Text(studioDate(shoot.created))
            if shoot.pending { Text("\(count)/\(frames.count) 已完成") }
          }.font(.caption).foregroundStyle(muted)
        }
        Spacer()
        Button("再拍一组") { studio.reuse(shoot) }.font(.subheadline).frame(minHeight: 44).disabled(
          studio.canResume || shoot.pending)
      }
      HStack(spacing: 10) {
        ForEach(frames) { frame in
          if frame.state == "done" {
            NavigationLink {
              if #available(iOS 18.0, *), !reduceMotion {
                Detail(shoot: shoot, initial: frame.id)
                  .navigationTransition(.zoom(sourceID: frame.id, in: transition))
              } else {
                Detail(shoot: shoot, initial: frame.id)
              }
            } label: {
              RemotePhoto(id: frame.id).sampleTransition(transition, id: frame.id)
            }.accessibilityIdentifier("result").accessibilityLabel("查看作品")
          } else {
            RoundedRectangle(cornerRadius: 16).fill(ink.opacity(0.06)).aspectRatio(
              0.75, contentMode: .fit
            )
            .overlay {
              VStack(spacing: 10) {
                if frame.pending && frames.first(where: \.pending)?.id == frame.id {
                  ProgressView()
                }
                Text(frame.label).font(.caption).foregroundStyle(muted)
              }
            }
          }
        }
      }
    }
  }
}

struct ZoomImage: View {
  let image: UIImage
  @State private var scale: CGFloat = 1
  @State private var offset: CGSize = .zero
  @GestureState private var drag: CGSize = .zero
  @GestureState private var pinch: CGFloat = 1
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  var body: some View {
    GeometryReader { g in
      Image(uiImage: image).resizable().scaledToFit().frame(
        width: g.size.width, height: g.size.height
      )
      .scaleEffect(max(1, min(5, scale * pinch)))
      .offset(x: offset.width + drag.width, y: offset.height + drag.height)
      .contentShape(Rectangle())
      .gesture(
        MagnifyGesture().updating($pinch) { v, s, _ in s = v.magnification }.onEnded { v in
          scale = max(1, min(5, scale * v.magnification))
          offset = bound(offset, g.size)
        }
      )
      .gesture(
        DragGesture().updating($drag) { v, s, _ in s = v.translation }.onEnded { v in
          offset = bound(
            CGSize(
              width: offset.width + v.translation.width,
              height: offset.height + v.translation.height), g.size)
        }, including: scale > 1 ? .all : .none
      )
      .onTapGesture(count: 2) {
        withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
          scale = scale == 1 ? 2.2 : 1
          offset = .zero
        }
      }
    }.clipped()
  }
  func bound(_ value: CGSize, _ size: CGSize) -> CGSize {
    let fit = min(size.width / image.size.width, size.height / image.size.height)
    let x = max(0, (image.size.width * fit * scale - size.width) / 2)
    let y = max(0, (image.size.height * fit * scale - size.height) / 2)
    return CGSize(width: min(x, max(-x, value.width)), height: min(y, max(-y, value.height)))
  }
}

struct RemotePhoto: View {
  @Environment(Studio.self) private var studio
  let id: String
  var large = false
  var onImage: ((UIImage) -> Void)?
  @State private var image: UIImage?
  @State private var failed = false
  @State private var attempt = 0
  var body: some View {
    Group {
      if large {
        Color.clear
      } else {
        Rectangle().fill(ink.opacity(0.05)).aspectRatio(0.75, contentMode: .fit)
      }
    }.overlay {
      if let image {
        if large {
          ZoomImage(image: image)
        } else {
          Image(uiImage: image).resizable().scaledToFill()
        }
      } else if failed {
        Button("重新加载") { attempt += 1 }
      } else {
        ProgressView()
      }
    }.clipShape(RoundedRectangle(cornerRadius: large ? 0 : 16))
      .task(id: attempt) {
        failed = false
        do {
          let data = try await studio.request("works/" + id)
          guard let decoded = UIImage(data: data) else { throw ServiceError("图片异常") }
          withAnimation(.easeIn(duration: 0.18)) { image = decoded }
          onImage?(decoded)
        } catch { failed = true }
      }
  }
}
struct Detail: View {
  @Environment(Studio.self) private var studio
  @Environment(\.dismiss) private var dismiss
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  let shoot: Shoot
  @State private var selected: String
  @State private var photos: [String: UIImage] = [:]
  @State private var saved = Set<String>()
  @State private var remove = false
  @State private var immersive = false
  init(shoot: Shoot, initial: String) {
    self.shoot = shoot
    _selected = State(initialValue: initial)
  }
  var frames: [Frame] {
    studio.shoots.first { $0.id == shoot.id }?.frames.filter { $0.state == "done" } ?? []
  }
  var body: some View {
    VStack(spacing: 14) {
      TabView(selection: $selected) {
        ForEach(frames) { frame in
          RemotePhoto(
            id: frame.id, large: true, onImage: { photos[frame.id] = $0 }
          )
          .tag(frame.id)
        }
      }.tabViewStyle(.page(indexDisplayMode: .never))
        .onTapGesture {
          withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) { immersive.toggle() }
        }
      if !immersive {
        if frames.count > 1 {
          Text("\((frames.firstIndex{$0.id==selected} ?? 0)+1) / \(frames.count)").font(.caption)
            .foregroundStyle(muted)
        }
        Button(action: save) {
          Primary(
            saved.contains(selected) ? "已保存到相册" : "保存到相册",
            saved.contains(selected) ? "checkmark" : "arrow.down.to.line")
        }
        .disabled(photos[selected] == nil || saved.contains(selected)).padding(.horizontal, 20)
        Button("用这组再拍") {
          dismiss()
          studio.reuse(shoot)
        }.frame(minHeight: 44).disabled(studio.canResume)
      }
    }.background((immersive ? Color.black : paper).ignoresSafeArea())
      .navigationTitle(shoot.mode == "demo" ? "演示样片" : "AI 生成写真")
      .navigationBarTitleDisplayMode(.inline).toolbar(.hidden, for: .tabBar)
      .toolbar(immersive ? .hidden : .visible, for: .navigationBar)
      .toolbar {
        Menu("更多", systemImage: "ellipsis") {
          Menu("评价这张照片") {
            ForEach(["愿意保存", "脸不像", "身形不对", "穿搭偏差", "姿势不对", "手部异常"], id: \.self) { value in
              Button {
                let id = selected
                studio.run {
                  let _: OK = try await studio.json("works/" + id, "PATCH", ["feedback": value])
                  try await studio.refresh()
                }
              } label: {
                if frames.first(where: { $0.id == selected })?.feedback == value {
                  Label(value, systemImage: "checkmark")
                } else {
                  Text(value)
                }
              }
            }
          }
          Button("删除这张作品", role: .destructive) { remove = true }
        }
      }
      .alert("仅删除这张作品？", isPresented: $remove) {
        Button("删除", role: .destructive) {
          let id = selected
          studio.run {
            let _: OK = try await studio.json("works/" + id, "DELETE")
            if let next = frames.first(where: { $0.id != id }) {
              selected = next.id
            } else {
              dismiss()
            }
            photos[id] = nil
            try await studio.refresh()
          }
        }
        Button("取消", role: .cancel) {}
      } message: {
        Text("同组其他作品与已经保存到相册的照片不受影响。")
      }
  }
  func save() {
    let id = selected
    guard let photo = photos[id] else { return }
    studio.run {
      let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
      guard status == .authorized else { throw ServiceError("请在系统设置中允许添加到相册") }
      try await PHPhotoLibrary.shared().performChanges {
        PHAssetChangeRequest.creationRequestForAsset(from: photo)
      }
      saved.insert(id)
      UINotificationFeedbackGenerator().notificationOccurred(.success)
    }
  }
}
