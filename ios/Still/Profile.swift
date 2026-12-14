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

private let angles = [
  ("face", "正脸照", "face.smiling"), ("body", "正面全身", "figure.stand"),
  ("left", "左侧脸", "person.crop.circle"), ("right", "右侧脸", "person.crop.circle"),
  ("side", "侧面全身", "figure.walk"),
]
func roleName(_ role: String) -> String { angles.first { $0.0 == role }?.1 ?? role }

struct ProfileEditor: View {
  @Environment(Studio.self) var studio
  @Environment(\.dismiss) var dismiss
  @Environment(\.accessibilityReduceMotion) var reduceMotion
  @State private var picker: PhotosPickerItem?
  @State private var camera = false
  @State private var checking = false
  @State private var expanded = false
  @State private var notices: [String: String] = [:]
  var role: String { studio.profileRole }
  var body: some View {
    @Bindable var model = studio
    NavigationStack {
      ScrollView {
        VStack(alignment: .leading, spacing: 18) {
          Text(studio.demo ? "演示模式仅在本机预览照片，不会上传。" : "自然光下拍摄本人，避免滤镜和遮挡。拍半身只需正脸，拍全身再补一张全身照。")
            .font(.subheadline).foregroundStyle(muted)
          HStack(spacing: 12) { ForEach(angles.prefix(2), id: \.0) { slot($0) } }
          DisclosureGroup("补充角度 · 可选", isExpanded: $expanded) {
            HStack(alignment: .top, spacing: 10) { ForEach(angles.suffix(3), id: \.0) { slot($0) } }
              .padding(.top, 12)
          }.font(.subheadline)
          Divider()
          Text(
            role == "body" || role == "side"
              ? "手机保持平视，自然站立，头脚完整入镜。"
              : role == "face" ? "平视镜头，保持自然表情。" : "向\(role=="left" ? "左":"右")转头约 45°，保持眼睛可见。"
          )
          .font(.callout)
          if checking { ProgressView("检查照片…") }
          if let message = notices[role] { Text(message).font(.footnote).foregroundStyle(.brown) }
          HStack {
            PhotosPicker(selection: $picker, matching: .images) {
              [isNew = studio.photos[role] == nil] in
              Primary(isNew ? "从相册添加" : "更换照片", "photo")
            }.onChange(of: picker) { _, item in
              guard let item else { return }
              checking = true
              Task {
                defer {
                  picker = nil
                  checking = false
                }
                do { try await accept(loadPhoto(item)) } catch {
                  notices[role] = error.localizedDescription
                }
              }
            }
            Button("拍摄", systemImage: "camera") {
              Task {
                guard UIImagePickerController.isSourceTypeAvailable(.camera),
                  await AVCaptureDevice.requestAccess(for: .video)
                else {
                  notices[role] = "相机不可用，请检查权限或使用相册。"
                  return
                }
                camera = true
              }
            }.frame(minWidth: 90, minHeight: 50)
          }
          if studio.photos[role] != nil {
            Button("移除当前新照片", role: .destructive) {
              studio.photos[role] = nil
              notices[role] = nil
            }
          }
          if !studio.demo {
            if studio.roles.count > studio.maxImages {
              Text(
                "当前模型最多使用 \(studio.maxImages) 张，本次不使用"
                  + studio.roles.subtracting(studio.usedRoles).map(roleName).joined(separator: "、")
                  + "。未选中的新照片不会上传。"
              ).font(.footnote).foregroundStyle(.brown)
            }
            Toggle("提交时将新照片存入私人档案", isOn: $model.remember)
            Text("现在只在本机选图。提交生成时才上传。未开启存档时，新照片仅本次使用。").font(.footnote).foregroundStyle(muted)
          }
        }.padding(20).disabled(checking)
      }.background(paper).navigationTitle("我的形象")
        .toolbar { Button("完成") { dismiss() }.disabled(checking) }
        .interactiveDismissDisabled(checking)
        .fullScreenCover(isPresented: $camera) {
          Camera { image in
            camera = false
            if let image {
              checking = true
              Task {
                defer { checking = false }
                do { try await accept(image) } catch { notices[role] = error.localizedDescription }
              }
            }
          }.ignoresSafeArea()
        }
    }
  }
  func slot(_ item: (String, String, String)) -> some View {
    let (key, title, symbol) = item
    let active = key == role
    let status =
      studio.roles.contains(key)
      ? (studio.demo
        ? "本机预览"
        : !studio.usedRoles.contains(key)
          ? "未选用" : studio.photos[key] == nil ? "已存档" : studio.remember ? "提交时存档" : "仅本次使用")
      : !studio.demo && (key == "face" || (key == "body" && studio.full)) ? "必需" : "可选"
    return Button {
      withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.18)) { studio.profileRole = key }
    } label: {
      VStack(spacing: 6) {
        RoundedRectangle(cornerRadius: 16).fill(.white).frame(
          height: key == "face" || key == "body" ? 148 : 90
        )
        .overlay {
          if let image = studio.photos[key] {
            Image(uiImage: image).resizable().scaledToFit()
          } else {
            Image(systemName: studio.roles.contains(key) ? "checkmark.circle.fill" : symbol).font(
              .largeTitle.weight(.light))
          }
        }.clipShape(RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(active ? ink : .clear, lineWidth: 2))
        Text(title).font(.subheadline.weight(.medium))
        Text(status).font(.caption).foregroundStyle(muted)
      }.foregroundStyle(active ? ink : muted).frame(maxWidth: .infinity)
    }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
  }
  func accept(_ image: UIImage) async throws {
    notices[role] = try await check(image, body: role == "body" || role == "side")
    studio.photos[role] = image
    if notices[role] == nil { UISelectionFeedbackGenerator().selectionChanged() }
  }
}

struct Personal: View {
  @Environment(Studio.self) var studio
  @State private var remove = ""
  var body: some View {
    NavigationStack {
      List {
        Section {
          Button {
            studio.openProfile()
          } label: {
            HStack {
              Label("我的形象", systemImage: "person.crop.circle")
              Spacer()
              Text("\(studio.roles.count) 张")
              Image(systemName: "chevron.right").font(.caption)
            }
          }.disabled(studio.canResume)
          Button {
            studio.showCredits = true
          } label: {
            HStack {
              Label("可用额度", systemImage: "photo.stack")
              Spacer()
              Text("\(studio.account?.credits ?? 0) 张")
              Image(systemName: "chevron.right").font(.caption)
            }
          }
        } header: {
          Text(studio.preview ? "本地演示" : studio.account?.email ?? "").textCase(nil)
        }
        Section {
          NavigationLink("照片与隐私") {
            List {
              Text(
                studio.demo
                  ? "仅展示固定样片。参考图与本人照留在本机，创作描述和反馈保存在工作室。"
                  : "经你确认后，\(studio.recipient) 会处理照片。工作室不保存参考图原图。\(studio.disclosure)")
              Text("作品默认保留 30 天。保存到系统相册的照片请在相册内删除。")
              Button("删除形象档案", role: .destructive) { remove = "形象档案" }
            }.scrollContentBackground(.hidden).background(paper).navigationTitle("照片与隐私")
          }
          NavigationLink("账号设置") {
            List {
              Text(studio.account?.email ?? "")
              Button("退出登录") { studio.reset() }
              Button("注销账号", role: .destructive) { remove = "账号" }
            }.scrollContentBackground(.hidden).background(paper).navigationTitle("账号设置")
          }
        }
      }.scrollContentBackground(.hidden).background(paper).navigationTitle("我的")
    }.alert(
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
