import Photos
import SwiftUI

struct Library: View {
  @Environment(Studio.self) var studio
  var body: some View {
    NavigationStack {
      ScrollView {
        if studio.shoots.isEmpty {
          VStack(spacing: 18) {
            Image(systemName: "photo.stack").font(.system(size: 48, weight: .thin))
            Text("你的第一组写真").font(.title2)
            Text("生成后，作品会在这里保留 30 天。").foregroundStyle(muted)
            Button("开始创作") { studio.tab = 0 }.buttonStyle(.borderedProminent)
          }.padding(.top, 120)
        }
        LazyVStack(spacing: 26) {
          ForEach(studio.shoots) { shoot in
            VStack(alignment: .leading, spacing: 12) {
              HStack {
                Text(shoot.mode == "demo" ? "演示样片" : (shoot.crop == "full" ? "全身写真" : "半身写真")).font(
                  .headline)
                Text(shoot.created.prefix(10)).font(.caption).foregroundStyle(muted)
                Spacer()
                Button("再拍一组") {
                  studio.compose(reference: nil, sample: false)
                  studio.style = shoot.style
                  studio.selected = Set(shoot.style.keys)
                  studio.full = shoot.crop == "full"
                  studio.edit = shoot.edit
                }.font(.subheadline)
              }
              HStack(spacing: 10) {
                ForEach(shoot.frames) { frame in
                  if frame.state == "done" {
                    NavigationLink(destination: Detail(frame: frame, demo: shoot.mode == "demo")) {
                      RemotePhoto(id: frame.id)
                    }.accessibilityIdentifier("result")
                  } else {
                    ZStack {
                      Rectangle().fill(ink.opacity(0.06)).aspectRatio(0.75, contentMode: .fit)
                      VStack {
                        if frame.pending { ProgressView() }
                        Text(frame.label).font(.caption)
                      }
                    }.clipShape(RoundedRectangle(cornerRadius: 16))
                  }
                }
              }
            }
          }
        }.padding(20)
      }.background(paper).navigationTitle("作品").refreshable { try? await studio.refresh() }
    }
  }
}

struct RemotePhoto: View {
  @Environment(Studio.self) private var studio
  var id: String
  var onImage: ((UIImage) -> Void)?
  @State private var image: UIImage?
  @State private var failed = false
  @State private var attempt = 0
  var body: some View {
    ZStack {
      Rectangle().fill(ink.opacity(0.05)).aspectRatio(0.75, contentMode: .fit)
        .overlay {
          if let image {
            Image(uiImage: image).resizable().scaledToFit()
          } else if failed {
            Button("重新加载") { attempt += 1 }
          } else {
            ProgressView()
          }
        }
    }.clipShape(RoundedRectangle(cornerRadius: 16)).task(id: attempt) {
      failed = false
      do {
        let data = try await studio.request("works/" + id)
        guard let decoded = UIImage(data: data) else { throw ServiceError("图片异常") }
        image = decoded
        onImage?(decoded)
      } catch { failed = true }
    }
  }
}

struct Detail: View {
  @Environment(Studio.self) var studio
  @Environment(\.dismiss) var dismiss
  let frame: Frame
  let demo: Bool
  @State private var photo: UIImage?
  @State private var remove = false
  @State private var saved = false
  @State private var feedback = ""
  var body: some View {
    ScrollView {
      VStack(spacing: 18) {
        RemotePhoto(id: frame.id, onImage: { photo = $0 })
        Button {
          if let photo {
            studio.run {
              let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
              guard status == .authorized else { throw ServiceError("请在系统设置中允许添加到相册") }
              try await PHPhotoLibrary.shared().performChanges {
                PHAssetChangeRequest.creationRequestForAsset(from: photo)
              }
              saved = true
            }
          }
        } label: {
          Primary(saved ? "已保存到相册" : "保存到相册", saved ? "checkmark" : "arrow.down.to.line")
        }
        .disabled(photo == nil || saved)
        Menu {
          ForEach(["愿意保存", "脸不像", "身形不对", "穿搭偏差", "姿势不对", "手部异常"], id: \.self) { item in
            Button(item) {
              studio.run {
                let _: OK = try await studio.json("works/" + frame.id, "PATCH", ["feedback": item])
                feedback = item
                try await studio.refresh()
              }
            }
          }
        } label: {
          Label(
            feedback.isEmpty ? (frame.feedback.isEmpty ? "评价这张照片" : frame.feedback) : feedback,
            systemImage: "bubble.left")
        }
      }.padding(20)
    }.background(paper).navigationTitle(demo ? "演示样片" : "AI 生成写真").navigationBarTitleDisplayMode(
      .inline
    )
    .toolbar { Button("删除", systemImage: "trash", role: .destructive) { remove = true } }
    .alert("删除这张作品？", isPresented: $remove) {
      Button("删除", role: .destructive) {
        studio.run {
          let _: OK = try await studio.json("works/" + frame.id, "DELETE")
          dismiss()
          try await studio.refresh()
        }
      }
      Button("取消", role: .cancel) {}
    }
  }
}
