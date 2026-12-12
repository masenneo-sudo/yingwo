import SwiftUI

let fields = [
  ("outfit", "穿搭", "tshirt"), ("pose", "姿势", "figure.stand"), ("scene", "场景", "building.2"),
  ("lighting", "光线", "sun.max"), ("framing", "构图", "viewfinder"),
]
struct Editor: View {
  @Environment(Studio.self) private var studio
  @State private var approved = ""
  @State private var confirm = false
  @State private var parsing = false
  var body: some View {
    @Bindable var model = studio
    ScrollView {
      VStack(alignment: .leading, spacing: 18) {
        if let photo = studio.reference {
          HStack(spacing: 16) {
            Image(uiImage: photo).resizable().scaledToFill().frame(width: 92, height: 120)
              .clipShape(RoundedRectangle(cornerRadius: 16))
            VStack(alignment: .leading, spacing: 10) {
              Text(studio.sample ? "书店的午后" : "我的参考图").font(.title3.bold())
              if studio.sample {
                Text("选择想借鉴的部分，点文字可修改。").font(.subheadline).foregroundStyle(muted)
              } else if studio.relay?.canAnalyze == false {
                Text("当前中转站仅提供生图。请手填风格，参考图留在本机。")
                  .font(.footnote).foregroundStyle(muted)
              } else {
                Text(studio.demo ? "演示模式只返回示例标签，可手动修改。" : "可手填，或让 AI 识别照片细节。").font(.footnote)
                  .foregroundStyle(muted)
                Button("解析参考图", systemImage: "sparkles") { approved = studio.consent; parsing = true }.buttonStyle(.bordered)
              }
            }
          }
        }
        Text("想借鉴哪些细节？").font(.headline)
        VStack(spacing: 0) {
          ForEach(fields, id: \.0) { key, title, symbol in
            HStack(alignment: .top, spacing: 12) {
              Button {
                if !studio.selected.insert(key).inserted { studio.selected.remove(key) }
              } label: {
                Image(
                  systemName: studio.selected.contains(key) ? "checkmark.circle.fill" : "circle"
                ).font(.title3).foregroundStyle(
                  studio.selected.contains(key) ? ink : muted.opacity(0.6))
              }.accessibilityLabel(title)
              VStack(alignment: .leading, spacing: 5) {
                Text(title).font(.caption).foregroundStyle(muted)
                TextField(
                  "填写\(title)要求",
                  text: Binding(
                    get: { studio.style[key] ?? "" },
                    set: {
                      studio.style[key] = $0
                      studio.selected.insert(key)
                    }), axis: .vertical
                )
                .font(.subheadline).foregroundStyle(
                  studio.selected.contains(key) ? ink : muted.opacity(0.6))
              }
            }.padding(.vertical, 12)
            if key != "framing" { Divider() }
          }
        }.padding(.horizontal, 16).background(.white, in: RoundedRectangle(cornerRadius: 18))
        Picker("景别", selection: $model.full) {
          Text("半身写真").tag(false)
          Text("全身写真").tag(true)
        }.pickerStyle(.segmented)
        Button {
          studio.profileSheet = true
        } label: {
          HStack {
            Image(systemName: "person.crop.circle").font(.title2)
            Text("我的形象").fontWeight(.medium)
            Spacer()
            Text(
              studio.roles.isEmpty ? (studio.demo ? "使用样片" : "补充本人照") : "已选 \(studio.roles.count) 张"
            ).font(.subheadline)
            Image(systemName: "chevron.right").font(.caption)
          }.padding().background(.white, in: RoundedRectangle(cornerRadius: 18))
        }
        TextField("还有什么想改的？例如换成雨后的街道", text: $model.edit, axis: .vertical)
          .lineLimit(2...5).font(.subheadline).padding().background(
            .white, in: RoundedRectangle(cornerRadius: 18))
        if let relay = studio.relay {
          VStack(alignment: .leading, spacing: 5) {
            Label("第三方中转站", systemImage: "network").font(.subheadline.bold())
            Text(relay.recipient).font(.footnote)
            Text("生图模型 · " + relay.model).font(.footnote).foregroundStyle(muted)
          }
          .frame(maxWidth: .infinity, alignment: .leading).padding(14)
          .background(.white, in: RoundedRectangle(cornerRadius: 16))
        }
        if studio.maxImages == 4 {
          Text("当前模型最多使用 4 张本人照，依次选用正脸、正面全身、左脸、右脸和侧面全身。未选中的新照片不会上传。")
            .font(.footnote).foregroundStyle(muted)
        }
        Text(studio.demo ? "演示模式仅返回两张固定样片，不会用本人照生图。" : "每组预占 2 张，失败自动退回。作品默认保留 30 天。").font(
          .footnote
        ).foregroundStyle(muted)
      }.padding(20)
    }.scrollDismissesKeyboard(.interactively)
      .disabled(studio.canResume)
      .safeAreaInset(edge: .bottom) {
        Button {
          approved = studio.consent
          confirm = true
        } label: {
          Primary(
            studio.canResume ? "重试原任务" : (studio.demo ? "体验出片 · 2 张" : "生成写真 · 2 张"), "sparkles")
        }
        .accessibilityIdentifier("generate").padding(.horizontal, 20).padding(.vertical, 8)
        .background(paper)
      }
      .background(paper).navigationTitle("拍同款").navigationBarTitleDisplayMode(.inline)
      .alert(studio.demo ? "本地演示" : "允许解析参考图？", isPresented: $parsing) {
        Button("同意并解析") { studio.run { try await studio.analyze(approved: approved) } }
        Button("取消", role: .cancel) {}
      } message: {
        Text(
          studio.demo
            ? "仅在设备上显示固定示例标签，不上传照片。"
            : "仅使用有权处理的图片。参考图将发给 \(studio.recipient) 提取风格，工作室不保存原图。\(studio.disclosure)")
      }
      .alert(studio.demo ? "使用 2 张演示额度？" : "确认照片授权", isPresented: $confirm) {
        Button(studio.demo ? "确认体验" : "同意并生成") { studio.run { try await studio.submit(approved: approved) } }
        Button("取消", role: .cancel) {}
      } message: {
        Text(
          studio.demo
            ? "返回固定样片，不调用付费模型，不上传本人照。"
            : "我已成年并仅为本人创作。同意将本人照和选中描述发送给 \(studio.recipient) 生成写真。\(studio.remember ? "本次新照片会保存为私人档案，直至主动删除。" : "新照片仅本次使用，任务完成后清理。")\(studio.disclosure)"
        )
      }
  }
}
