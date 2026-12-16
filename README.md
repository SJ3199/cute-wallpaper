# Cute 壁纸 · v7.0 候选工作流

[在线画廊](https://sj3199.github.io/cute-wallpaper/) · 01–19 已完成，下一批 20。工程升级期间不启动新批次。

按顺序读完本页、[AGENTS.md](AGENTS.md)、[定稿](docs/规则要点-定稿.md)、[工作流](docs/README-完整工作流.md)、[历史](docs/版本与规则更新记录.md)、[总控](prompts/总控Agent.md)、[分析](prompts/分析提炼Agent.md)、[引擎](engine/SKILL.md)，再读代码、依赖、打包脚本和目录。仓库执行以 AGENTS.md 为首，数值只维护在 [规则源](engine/quality-rules.json)。

使用 Node.js，运行 `sh setup.sh` 安装锁定依赖并测试。进入 engine 后运行 `npm run benchmark` 从现有素材重算历史基准。详见[冲突审查](docs/v7-冲突审查.md)与[测量说明](engine/benchmarks/README.md)。

AI 研究参考并原创编写曲线，独立绘制整幅前景与三背景。元素、排版、透明前景、完整图、审核凭证依次过关。缺真实视觉能力就停止。用户需同时看到三张独立完整图，明确确认当前版本后才能打包与同步。程序无上传、推送或发帖功能。

历史 engine.py、requirements.txt、examples 和 pack_netdisk.py 仅用于考古，禁止新批调用。画廊与锁屏维护见[备忘](docs/画廊维护.md)。

Muse 接手和重跑入口见[四组猫咪测试](examples/four-cats-workflow/README.md)。
