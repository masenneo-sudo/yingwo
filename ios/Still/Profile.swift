import AVFoundation
import PhotosUI
import SwiftUI
import Vision

func loadPhoto(_ item: PhotosPickerItem) async throws -> UIImage {
  guard let data = try await item.loadTransferable(type: Data.self),
    let source = CGImageSourceCreateWithData(data as CFData, nil),
    let preview = CGImageSourceCreateThumbnailAtIndex(
      source, 0,
      [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: 2048,
      ] as CFDictionary)
  else { throw ServiceError("无法读取照片，请确认原片已下载") }
  return UIImage(cgImage: preview)
}

private func check(_ image: UIImage, body: Bool) async throws -> String? {
  guard let cg = image.cgImage else { throw ServiceError("无法读取照片") }
  let face = VNDetectFaceRectanglesRequest()
  let pose = VNDetectHumanBodyPoseRequest()
  let quality = VNDetectFaceCaptureQualityRequest()
  let handler = VNImageRequestHandler(cgImage: cg)
  try handler.perform([face, pose, quality])
  if (face.results?.count ?? 0) > 1 || (pose.results?.count ?? 0) > 1 {
    throw ServiceError("请使用单人照")
  }
  if body {
    guard let first = pose.results?.first else { return "没看清全身，请确认从头到脚均在画面内。" }
    let points = try first.recognizedPoints(.all)
    if (points[.leftAnkle]?.confidence ?? 0) < 0.25 || (points[.rightAnkle]?.confidence ?? 0) < 0.25
    {
      return "未看清脚踝，请确认双脚没有被裁掉。"
    }
  } else {
    guard let f = face.results?.first else { throw ServiceError("没有识别到面部，请正对镜头、移除遮挡") }
    if f.boundingBox.height < 0.13 || (quality.results?.first?.faceCaptureQuality ?? 1) < 0.28 {
      return "面部偏小或光线不足，建议靠近镜头重拍。"
    }
  }
  return nil
}

struct Camera: UIViewControllerRepresentable {
  let completion: (UIImage?) -> Void
  func makeCoordinator() -> Coordinator { Coordinator(completion) }
  func makeUIViewController(context: Context) -> UIImagePickerController {
    let vc = UIImagePickerController()
    vc.sourceType = .camera
    vc.delegate = context.coordinator
    return vc
  }
  func updateUIViewController(_ vc: UIImagePickerController, context: Context) {}
  final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate
  {
    let finish: (UIImage?) -> Void
    init(_ finish: @escaping (UIImage?) -> Void) { self.finish = finish }
    func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { finish(nil) }
    func imagePickerController(
      _ picker: UIImagePickerController,
      didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
    ) {
      guard let source = info[.originalImage] as? UIImage else {
        finish(nil)
        return
      }
      let factor = min(1, 2048 / max(source.size.width, source.size.height))
      let size = CGSize(width: source.size.width * factor, height: source.size.height * factor)
      let format = UIGraphicsImageRendererFormat()
      format.scale = 1
      finish(
        UIGraphicsImageRenderer(size: size, format: format).image { _ in
          source.draw(in: CGRect(origin: .zero, size: size))
        })
    }
  }
}

struct ProfileEditor: View {
  @Environment(Studio.self) private var studio
  @Environment(\.dismiss) private var dismiss
  @State private var role = "face"
  @State private var picker: PhotosPickerItem?
  @State private var camera = false
  @State private var message: String?
  @State private var checking = false
  private let poses = [
    ("face", "正面人脸", "face.smiling"), ("body", "正面全身", "figure.stand"),
    ("left", "左侧脸", "person.crop.circle"), ("right", "右侧脸", "person.crop.circle"),
    ("side", "侧面全身", "figure.walk"),
  ]
  var body: some View {
    @Bindable var model = studio
    NavigationStack {
      ScrollView {
        VStack(alignment: .leading, spacing: 20) {
          Text("请在自然光下拍摄本人，避免滤镜和遮挡。先拍正脸，拍全身写真时再补充全身照。").foregroundStyle(muted).font(.subheadline)
          LazyVGrid(
            columns: [GridItem(.flexible()), GridItem(.flexible()), GridItem(.flexible())],
            spacing: 16
          ) {
            ForEach(poses, id: \.0) { key, label, symbol in
              Button {
                role = key
              } label: {
                VStack {
                  ZStack {
                    RoundedRectangle(cornerRadius: 16).fill(.white).frame(height: 122)
                    if let image = studio.photos[key] {
                      Image(uiImage: image).resizable().scaledToFit().frame(height: 118).clipShape(
                        RoundedRectangle(cornerRadius: 14))
                    } else {
                      Image(
                        systemName: studio.roles.contains(key) ? "checkmark.circle.fill" : symbol
                      ).font(.title)
                    }
                  }.overlay(
                    RoundedRectangle(cornerRadius: 16).stroke(
                      role == key ? ink : .clear, lineWidth: 2))
                  Text(label).font(.caption)
                }
              }
            }
          }
          Text(
            role == "body" || role == "side"
              ? "手机保持平视，自然站立，头脚完整入镜。" : role == "face" ? "平视镜头，保持自然表情。" : "向对应方向转头约 45°，保持眼睛可见。"
          ).font(.subheadline)
          if let message { Text(message).foregroundStyle(.brown).font(.footnote) }
          if checking { ProgressView("检查照片…") }
          PhotosPicker(selection: $picker, matching: .images) { Primary("从相册添加", "photo") }
            .onChange(of: picker) { _, value in
              guard let value else { return }
              checking = true
              Task {
                do { try await accept(loadPhoto(value)) } catch {
                  message = error.localizedDescription
                }
                picker = nil
                checking = false
              }
            }
          Button("拍摄照片", systemImage: "camera") {
            Task {
              guard UIImagePickerController.isSourceTypeAvailable(.camera),
                await AVCaptureDevice.requestAccess(for: .video)
              else {
                message = "相机不可用，请检查权限或使用相册。"
                return
              }
              camera = true
            }
          }.frame(maxWidth: .infinity)
          if studio.photos[role] != nil {
            Button("移除当前新照片", role: .destructive) { studio.photos[role] = nil }
          }
          if studio.demo {
            Text("演示模式只在本机预览本人照，完成体验或退出后清除。").font(.footnote).foregroundStyle(muted)
          } else {
            Toggle("生成时保存新照片到私人档案", isOn: $model.remember)
            Text("未开启时新照片只用于本次生成。已保存的档案可在「我的」中删除。").font(.footnote)
          }
        }.padding(20).disabled(checking)
      }.background(paper).navigationTitle("我的形象")
        .toolbar { Button("完成") { dismiss() }.disabled(checking) }
        .fullScreenCover(isPresented: $camera) {
          Camera { image in
            camera = false
            if let image {
              checking = true
              Task {
                do { try await accept(image) } catch { message = error.localizedDescription }
                checking = false
              }
            }
          }.ignoresSafeArea()
        }
    }
  }
  func accept(_ image: UIImage) async throws {
    message = try await check(image, body: role == "body" || role == "side")
    studio.photos[role] = image
  }
}

struct Personal: View {
  @Environment(Studio.self) private var studio
  @State private var remove = ""
  var body: some View {
    NavigationStack {
      List {
        Section {
          Text(studio.preview ? "本地演示" : studio.account?.email ?? "").font(.headline)
          LabeledContent("可用额度", value: "\(studio.account?.credits ?? 0) 张")
          Button("我的形象 · \(studio.roles.count) 张", systemImage: "person.crop.circle") {
            studio.profileSheet = true
          }
        }
        Section("数据与隐私") {
          Text(
            studio.demo
              ? "当前使用固定样片。参考图和本人照仅在设备上预览。创作描述和反馈会保存到服务端。"
              : "经你确认后，\(studio.recipient) 将处理照片。工作室不保存参考图原图。作品默认保留 30 天。已下载到相册的作品需自行删除。"
          )
          .font(.footnote).foregroundStyle(muted)
          Button("删除形象档案", role: .destructive) { remove = "形象档案" }
          Button("注销账号", role: .destructive) { remove = "账号" }
        }
        Button("退出登录") { studio.reset() }
      }.scrollContentBackground(.hidden).background(paper).navigationTitle("我的")
        .alert(
          "确认删除\(remove)？",
          isPresented: Binding(get: { !remove.isEmpty }, set: { if !$0 { remove = "" } }),
          presenting: remove
        ) { what in
          Button("确认删除", role: .destructive) {
            studio.run {
              if what == "账号" {
                let _: OK = try await studio.json("me", "DELETE")
                studio.reset()
              } else {
                let _: OK = try await studio.json("profiles", "DELETE")
                studio.photos = [:]
                try await studio.refresh()
              }
            }
          }
          Button("取消", role: .cancel) {}
        } message: { what in
          Text(what == "账号" ? "将删除所有形象、作品和额度。此操作不可撤销。" : "会清空本人照片并取消进行中的任务，已出片的作品保留。")
        }
    }
  }
}
