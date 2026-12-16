# 接手入口（只读这一页起步）

Cute壁纸：01–20批已完成并上线，下一批21。画廊 https://sj3199.github.io/cute-wallpaper/

## 读什么（按序，共4份）
1. 本页
2. [AGENTS.md](AGENTS.md) 执行规范（最高优先级）
3. [engine/SKILL.md](engine/SKILL.md) 引擎用法与逐关审核
4. [docs/第20批测试复盘.md](docs/第20批测试复盘.md) 踩坑与解法

其余 docs/prompts 是历史与细节备查，不必通读；数值只看 engine/quality-rules.json。

## 怎么跑
1. `sh setup.sh` 装依赖并测试；重跑 examples/four-cats-workflow/job.json 验证环境。
2. 用户给主题后写新 job：10造型均分、主体/小元素按所选 profile 的 benchmarks/<档>.json 调尺寸数量，不盲试种子。
3. 逐关 G1单件→G3前景→G4完整图：真实打开每张图看，签名续跑。
4. 三张完整图一起给用户；用户明确确认前不打包、不上传网盘、不推画廊。
5. 确认后 pack 生成八件套，上传网盘同步空间/壁纸库/Cute壁纸/<批号-主题>/，画廊图放 assets/、文案恰好10个话题、改 index.html 后做JS语法检查。

## 硬规则速记
- 原创手绘贝塞尔，禁止生图转矢量、描摹、模板、单元平铺；参考图只取灵感。
- 背景1=真前景放大+高斯模糊(blur≈12)+错位；背景2=背景1移位+略暗；背景3=条纹等图案轮换。
- 造型按真实结构、圆弧无尖角、物件不加脸；同造型最多用2次。
- 历史 engine.py、pack_netdisk.py、requirements.txt 禁止新批调用。
