# Cute 壁纸 · v7.0 候选工作流

[在线画廊](https://sj3199.github.io/cute-wallpaper/) · 01–20 已完成，下一批 21。接手先读 [START-HERE.md](START-HERE.md)。

接手只读 START-HERE 列的4份；其余 docs/prompts 为备查。仓库执行以 AGENTS.md 为首，数值只维护在 [规则源](engine/quality-rules.json)。

使用 Node.js，运行 `sh setup.sh` 安装锁定依赖并测试。进入 engine 后运行 `npm run benchmark` 从现有素材重算历史基准。详见[冲突审查](docs/v7-冲突审查.md)与[测量说明](engine/benchmarks/README.md)。

AI 研究参考并原创编写曲线，独立绘制整幅前景与三背景。元素、排版、透明前景、完整图、审核凭证依次过关。缺真实视觉能力就停止。用户需同时看到三张独立完整图，明确确认当前版本后才能打包与同步。程序无上传、推送或发帖功能。

历史 engine.py、requirements.txt、examples 和 pack_netdisk.py 仅用于考古，禁止新批调用。画廊与锁屏维护见[备忘](docs/画廊维护.md)。

Muse 接手和重跑入口见[四组猫咪测试](examples/four-cats-workflow/README.md)。
