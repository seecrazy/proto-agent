---
name: local-verification
description: 从项目入口找到 Python、JavaScript 或 Swift 的最小真实检查
---

# 本地验证

1. 在任务目录调用 `inspect_build`，读本项目的说明、清单、锁文件和测试配置。本机存在解释器不代表安装了验证模块，不同目录/包管理器不能互换。无清单的纯源码工位也会给出最小可达命令。
2. 先做最小可复现检查。Python 优先用 `python3 -m pytest` 指向相关测试；纯脚本项目用 `python3 -m compileall .` 让真实解释器过一遍全部源码。Node 优先用声明的包管理器和 `package.json` 现有脚本（先确认脚本确实验证目标）；TypeScript 用 `npx tsc`。Swift Package 分别运行 `swift build` 和 `swift test`。用数组 argv；不要在命令里假造产物或测试报告。
3. 验收门的回执规则：工位里写下的 Swift/Python/TS 源码或测试文件会强制要求真实回执——测试回执不洗白构建（只有 xcodebuild test 有输出守卫能顺带算构建；pytest/swift test 只算测试，构建要 compileall/swift build/tsc 单独满足）；`npm test` 只是脚本入口、不算构建；无 pytest 时可用 `python3 -m unittest`。自写 check 脚本（`python verify.py`、`python -c`）永远不算回执，别拿它自证完成；缺回执时观察里会给按语言与实际缺失项的最小命令提示。
4. 测试失败先区分缺依赖、零测试、超时和断言失败。保持相关检查的原命令；修复后重跑，明确记录退出码以及未验证的范围。不要自动装包或跑未审查的网络命令。
5. 如果是界面任务，构建成功不能替代实际点击、截图或设备验证。本运行时没有这样的证据时请明确「未验证」，别编造结果。
