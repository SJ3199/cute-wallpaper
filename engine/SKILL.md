# Node.js / Paper.js 引擎 · v7.0

按 AGENTS.md 与定稿执行。在仓库根运行 `sh setup.sh`，随后在 engine 目录操作。Node 最低版本见 package.json。脚本只处理本地文件，不含在线模型调用，也不需要 API 密钥。

## 输入与运行

运行 `node pipeline.js /绝对路径/job.json ../output`。job 是 JSON 对象，以下为字段契约。绘图由具备读图能力的 Agent 按本批参考和原创设定编写，禁止通过关键词套用预设。

- batch 为带序号的字符串，seed 为整数，layoutSeed 可选，只改变重排。profile 取规则源的一个键。theme、references 来源数组、concept 设定图路径或记录、corrections 修正数组必填。首次 corrections 为空，修正逐次追加含 id、problem、change 的对象。
- elements 每项对应一个实例，含唯一字符串 id、kind（main 或 small）、animal 布尔值及 paths。主体另含 variant，按实际情况写 action、prop、accessory，未使用的字段省略。同类名称统一。每个独立附属部件用相同 part 标记其所属全部路径，生成 主体ID/part 独立预览。需单独检查的配饰必须标记。
- paths 按覆盖顺序排列。每条含单段路径数据 d（M 起笔，C 或 Q 曲线，填充用 Z 闭合，结束前回到起点，禁直线拼接）、fill 和/或 stroke（六位十六进制色值），描边另填正数 sw。动物面部主要色块标 face 为 true，眼睛、描边、附属件不能代替面部双色。局部坐标以设计像素计，自动按外框居中。不可传位图、SVG 文本、模板或参考图。
- backgrounds 为有序三项，每项含 base 底色和整幅坐标的 paths。前两项另含正数 blur（高斯标准差），末项无模糊。错位、形状、轮换由作者设计。数值读取 quality-rules.json，参见 benchmarks/README.md。

## 视觉审查与续跑

运行生成 output/批号/版本哈希/ 下的 report.json、各阶段图片和 G1、G3、G4 的 request 文件。缺凭证返回非零，保留待审材料。每个请求出现后先用 Codex 的 view_image 或其他多模态工具逐张打开 images 里的文件；G1 先盲辨，再对照元素和参考。不能读取即停止，不生成替代描述。无自动 PASS。

1. 由受信视觉审核端准备 Ed25519 密钥对，用户确认记录端使用独立密钥对。私钥留在各自签署端，不进仓库、作业或模型提示。流水线从 VISION_PUBLIC_KEY 和 USER_PUBLIC_KEY 读取受信 PEM 文件路径。密钥部署和信任由操作方控制。
2. 审核端写 JSON 证据，含 version、实际 model、tool 和 views 数组。每张填写 file、sha256、readRef（真实调用记录）、location、observation、checks（请求列出的每个键对应布尔判断）、issues（各项含 location 和 problem）。有失败检查必须给问题。不得预填、批量勾选或模拟读图。
3. 审核端设 VISION_PRIVATE_KEY 为签署密钥路径，运行 `node attest.js 路径/G1.request.json 证据.json`，把得到的 G1.receipt.json 放在请求旁，原命令续跑。G3、G4 同理。签名用于防篡改，不证明审查者诚实；应能按 readRef 追查原始调用。此文件协议也可接其他真实多模态审核端。
4. G2 内部自动重采样，超限终止。视觉失败必须按报告定位，重画指定元素、重排或重配色，记录 corrections 并重跑。超过修订预算停止诊断。输入变更生成新交付版本。只改背景且前景凭证有效时，核验并复用 G1、G2 和 G3。只重排时复用 G1，重审前景和完整图。引擎、规则、锁文件、所选基准或造型变更会让对应凭证失效。三张完整图仍逐张检查，以判断相互差异。手改渲染文件将被拒绝，保留原审计目录并通过修正源稿重建。仅当前运行重新验证的报告有效。
5. G5 内审通过后按完整工作流一次分别展示三张图。仅当用户明确确认该版本，确认记录端方可用 USER_PRIVATE_KEY 和 `node attest.js 路径/confirmation.request.json 确认记录.json` 绑定请求。确认记录含 version、完整 images 清单、confirm 布尔值、messageRef 和用户原话 quote。拒绝代签、猜测同意或复用历史消息。运行原命令追加独立参数 pack，重新验证并在版本目录的 delivery 生成八件套。无网盘或 Git 写入。禁止把内部函数、旧报告或散落的预览当作发布授权。

## 控制一批的绘制与审核成本

先画每个结构变体的一份主稿及关键配饰，真实看显示尺寸和细节图。确认猫脸、帽檐、镜框等基本结构后，再补本批实例和小元素。全量 G1 优先按编号把真实渲染图整理成审查页，保持显示尺寸图可辨。仅对可疑局部单独放大，凭证仍逐图记录。程序输出先汇总问题编号和位置，再按需打开详细报告，避免把全量 JSON 放进对话。续跑前先确认上一次卡在哪一关。
