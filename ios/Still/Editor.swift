import PhotosUI
import SwiftUI

let fields = [
  ("outfit", "穿搭"), ("pose", "姿势"), ("lighting", "光线"),
  ("scene", "场景"), ("framing", "构图"),
]

struct Editor: View {
  @Environment(Studio.self) private var studio
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  @State private var expanded = false
  @State private var original = false
  @State private var replacement: PhotosPickerItem?
  @State private var approval: Approval?
  @State private var analyzing = false
  @State private var analysisMessage = ""
  @State private var comparison = false

  private var action: String {
    if studio.canResume { return "重试原任务" }
    if (studio.account?.credits ?? 0) < 2 { return "额度不足 · 查看明细" }
    if studio.demo { return "体验固定样片 · 2 张" }
    if let role = studio.missingRole { return role == "face" ? "添加正脸照" : "补充全身照" }
    return "核对照片与额度"
  }
  var body: some View {
    @Bindable var model = studio
    ScrollView {
      VStack(alignment: .leading, spacing: 18) {
        if let image = studio.reference {
          reference(image)
        } else {
          if studio.reused {
            Text("沿用上组的 \(studio.activeStyle.count) 项风格").font(.title3.bold())
            Button("清空风格") {
              studio.style = [:]
              studio.selected = []
              studio.reused = false
              studio.edit = ""
            }
          } else {
            Text("今天想拍什么？").font(.title2.bold())
          }
          descriptionField
          picker
        }
        styles
        Picker("景别", selection: $model.full) {
          Text("半身写真").tag(false)
          Text("全身写真").tag(true)
        }.pickerStyle(.segmented)
        if !studio.demo {
          Button {
            studio.openProfile(studio.missingRole ?? "face")
          } label: {
            HStack {
              Label("我的形象", systemImage: "person.crop.circle")
              Spacer()
              Text(studio.usedRoles.isEmpty ? "添加本人照" : "本次使用 \(studio.usedRoles.count) 张").font(
                .subheadline)
              Image(systemName: "chevron.right").font(.caption)
            }.frame(minHeight: 44)
          }
        }
        if studio.reference != nil { descriptionField }
        if let relay = studio.relay {
          Text("生图模型 · " + relay.model).font(.footnote).foregroundStyle(muted)
        }
        Text(studio.demo ? "仅展示两张固定样片，不上传照片。创作描述会保存到工作室。" : "每组预占 2 张，失败按张退回。作品默认保留 30 天。").font(
          .footnote
        ).foregroundStyle(muted)
      }.padding(.horizontal, 20).padding(.vertical, 12)
    }.scrollDismissesKeyboard(.interactively)
      .disabled(studio.canResume || analyzing)
      .safeAreaInset(edge: .bottom) {
        VStack(spacing: 9) {
          if studio.canResume {
            Text("提交结果待确认，重试将沿用原任务。").font(.footnote)
          } else if !studio.demo {
            Text("\(studio.recipient) · 预占 2 张").font(.footnote).foregroundStyle(muted)
          }
          Button {
            if !studio.canResume, (studio.account?.credits ?? 0) >= 2,
              let missing = studio.missingRole
            {
              studio.openProfile(missing)
            } else if !studio.canResume && (studio.account?.credits ?? 0) < 2 {
              studio.showCredits = true
            } else {
              approval = Approval(studio, analysis: false)
            }
          } label: {
            Primary(action, studio.missingRole != nil ? "camera" : "arrow.right")
          }
          .accessibilityIdentifier("generate").disabled(analyzing)
        }.padding(.horizontal, 20).padding(.vertical, 10).background(paper)
      }
      .background(paper).navigationTitle(studio.reference == nil ? "自由创作" : "拍同款")
      .navigationBarTitleDisplayMode(.inline).toolbar(.hidden, for: .tabBar)
      .navigationBarBackButtonHidden(analyzing)
      .sheet(item: $approval) { snapshot in
        ConsentSheet(approval: snapshot) {
          approval = nil
          if snapshot.analysis {
            analyze(snapshot.version)
          } else {
            studio.run { try await studio.submit(approved: snapshot.version) }
          }
        }.tint(ink)
      }
      .fullScreenCover(isPresented: $original) {
        ZStack(alignment: .topTrailing) {
          Color.black.ignoresSafeArea()
          if let image = studio.reference {
            ZoomImage(image: image).frame(maxWidth: .infinity, maxHeight: .infinity)
          }
          Button("关闭", systemImage: "xmark.circle.fill") { original = false }.labelStyle(.iconOnly)
            .font(.title).foregroundStyle(.white).padding()
        }
      }
  }

  private var descriptionField: some View {
    @Bindable var model = studio
    return TextField(
      studio.reference == nil ? "例如，穿浅色风衣，走在雨后的巴黎街头" : "还有什么想改的？", text: $model.edit,
      axis: .vertical
    )
    .lineLimit(2...6).padding(14).background(.white, in: RoundedRectangle(cornerRadius: 14))
  }
  private var picker: some View {
    PhotosPicker(selection: $replacement, matching: .images) { [empty = studio.reference == nil] in
      Label(empty ? "添加参考图" : "更换", systemImage: "photo").font(.subheadline)
        .frame(minHeight: 44)
    }.onChange(of: replacement) { _, item in
      guard let item else { return }
      studio.run {
        defer { replacement = nil }
        let image = try await loadPhoto(item)
        // A new picture should not inherit untouched AI fields from the previous image.
        if !studio.reused {
          studio.style = studio.style.filter { studio.touched.contains($0.key) }
          studio.selected.formIntersection(studio.style.keys)
        }
        studio.reference = image
        studio.sample = false
        studio.suggestions = [:]
        analysisMessage = ""
      }
    }
  }
  @ViewBuilder private func reference(_ image: UIImage) -> some View {
    VStack(alignment: .leading, spacing: 5) {
      Button {
        original = true
      } label: {
        Color.clear.frame(height: 222)
          .overlay {
            GeometryReader { geo in
              let overflow = max(
                0, geo.size.width * image.size.height / image.size.width - geo.size.height)
              Image(uiImage: image).resizable().scaledToFill()
                .frame(width: geo.size.width, height: geo.size.height, alignment: .top)
                .offset(y: -overflow * 0.23).accessibilityHidden(true)
            }
          }
          .clipped()
          .overlay(alignment: .bottomTrailing) {
            Label("查看原图", systemImage: "arrow.up.left.and.arrow.down.right")
              .font(.caption).foregroundStyle(.white).padding(10).background(
                .black.opacity(0.5), in: Capsule()
              ).padding(12)
          }.clipShape(RoundedRectangle(cornerRadius: 18))
      }.buttonStyle(.plain)
      HStack {
        if studio.sample {
          Text("书店的午后").font(.headline)
        } else if analyzing {
          ProgressView("正在提取风格…")
        } else if studio.relay?.canAnalyze == false {
          Text("请手填风格，参考图留在本机。").font(.footnote)
        } else {
          Button(studio.demo ? "填入示例风格" : "提取风格", systemImage: "sparkles") {
            approval = Approval(studio, analysis: true)
          }.frame(minHeight: 44)
        }
        Spacer()
        picker
      }
      if !analysisMessage.isEmpty { Text(analysisMessage).font(.footnote).foregroundStyle(muted) }
      if !studio.suggestions.isEmpty {
        DisclosureGroup("比较 \(studio.suggestions.count) 条建议", isExpanded: $comparison) {
          ForEach(fields, id: \.0) { key, title in
            if let value = studio.suggestions[key] {
              HStack {
                Text("\(title) · \(value)").font(.subheadline)
                Spacer()
                Button("采用") {
                  studio.style[key] = value
                  studio.selected.insert(key)
                  studio.touched.insert(key)
                  studio.suggestions[key] = nil
                }
              }.frame(minHeight: 44)
            }
          }
        }
      }
    }
  }
  private var styles: some View {
    VStack(alignment: .leading, spacing: 0) {
      if studio.reference != nil || studio.reused || expanded {
        ForEach(fields.prefix(expanded ? 5 : 3), id: \.0) { key, title in
          HStack(spacing: 6) {
            Text(title).font(.subheadline).foregroundStyle(muted).frame(
              minWidth: 42, alignment: .leading)
            TextField(
              "填写\(title)",
              text: Binding(
                get: { studio.style[key] ?? "" },
                set: {
                  studio.style[key] = $0
                  studio.touched.insert(key)
                  if $0.isEmpty { studio.selected.remove(key) } else { studio.selected.insert(key) }
                }), axis: .vertical
            ).font(.callout).foregroundStyle(studio.selected.contains(key) ? ink : muted)
            Button {
              studio.touched.insert(key)
              if !studio.selected.insert(key).inserted { studio.selected.remove(key) }
            } label: {
              Image(systemName: studio.selected.contains(key) ? "checkmark.circle.fill" : "circle")
                .font(.title3).frame(width: 44, height: 44)
            }.accessibilityLabel(title).accessibilityValue(
              studio.selected.contains(key) ? "已选" : "未选")
          }.padding(.vertical, 3)
          Divider()
        }
      }
      Button {
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.18)) { expanded.toggle() }
      } label: {
        HStack {
          Text(
            expanded
              ? "收起细节"
              : studio.reference == nil && !studio.reused
                ? "精细调整"
                : "场景与构图 · \(fields.suffix(2).filter{studio.activeStyle[$0.0] != nil}.count) 项")
          Spacer()
          Image(systemName: expanded ? "chevron.up" : "chevron.down")
        }.font(.subheadline).frame(minHeight: 44)
      }
    }
  }
  func analyze(_ version: String) {
    analyzing = true
    analysisMessage = ""
    Task {
      defer { analyzing = false }
      do {
        try await studio.analyze(approved: version)
        analysisMessage = "已提取风格，保留了手动修改。"
      } catch { analysisMessage = error.localizedDescription + "。可以继续手动填写。" }
    }
  }
}

private struct Approval: Identifiable {
  let id = UUID()
  let version: String
  let analysis: Bool
  let roles: [String]
  let profiles: [String]
  let remember: Bool
  @MainActor init(_ studio: Studio, analysis: Bool) {
    version = studio.consent
    self.analysis = analysis
    roles = studio.usedRoles
    profiles = studio.account?.profiles.map(\.id).sorted() ?? []
    remember = studio.remember
  }
}

private struct ConsentSheet: View {
  @Environment(Studio.self) var studio
  @Environment(\.dismiss) var dismiss
  let approval: Approval
  let confirm: () -> Void
  var changed: Bool {
    approval.version != studio.consent
      || (!approval.analysis
        && (approval.roles != studio.usedRoles
          || approval.profiles != (studio.account?.profiles.map(\.id).sorted() ?? [])))
  }
  var body: some View {
    NavigationStack {
      List {
        if changed {
          Text("服务商或档案已变更，请返回重新核对。").foregroundStyle(.red)
        } else if studio.demo {
          Text(
            approval.analysis
              ? "仅在设备上填入固定示例，不发送参考图。" : "展示两张固定样片，使用 2 张演示额度。不会上传照片或调用付费模型。创作描述会保存到工作室。")
        } else {
          Section("照片去向") {
            LabeledContent("接收方", value: studio.recipient)
            LabeledContent("发送内容", value: approval.analysis ? "仅这张参考图" : "本人照和选中描述")
            if !approval.analysis {
              ForEach(approval.roles, id: \.self) { key in
                LabeledContent(
                  roleName(key),
                  value: studio.photos[key] == nil ? "已存档" : approval.remember ? "提交时存档" : "仅本次使用")
              }
              if studio.roles.count > approval.roles.count {
                Text("超出模型上限的照片不会发送。").font(.footnote)
              }
            }
          }
          Section("留存方式") {
            Text(
              approval.analysis
                ? "请确认你有权使用这张图片。工作室不保存参考图原图。"
                : "我已成年并仅为本人创作。工作室在任务结束后清理临时本人照。私人档案保留至主动删除，作品默认保留 30 天。")
            Text(studio.disclosure)
          }.font(.footnote)
        }
        if !changed && !approval.analysis && !studio.canResume {
          LabeledContent("预占 2 张后", value: "剩余 \(max(0,(studio.account?.credits ?? 0)-2)) 张")
        }
      }.scrollContentBackground(.hidden).background(paper)
        .navigationTitle(approval.analysis ? "提取参考图风格" : "确认这组写真").navigationBarTitleDisplayMode(
          .inline
        )
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } } }
        .safeAreaInset(edge: .bottom) {
          Button(action: confirm) {
            Primary(
              approval.analysis
                ? (studio.demo ? "填入示例" : "同意提取 · 不扣出图张数")
                : studio.canResume ? "重试原任务" : studio.demo ? "确认体验" : "同意并生成 2 张")
          }.disabled(changed).opacity(changed ? 0.5 : 1).padding(.horizontal, 20).padding(
            .vertical, 10)
        }
    }.presentationDetents(studio.demo ? [.medium, .large] : [.large]).presentationDragIndicator(
      .visible)
  }
}
