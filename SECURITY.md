# 安全说明

## 凭据与隐私

- 本仓库**不包含**任何真实账号、密码、Cookie、Chrome 登录态或平台存档。
- 以下文件已被 `.gitignore` 忽略，请勿强制提交：
  - `credentials.json`（平台账号密码，可能为明文或 DPAPI 加密）
  - `.chrome-bot/`（Chrome 用户数据目录）
  - `platform_items.json`、`ledger.csv`、`logs/`、`userdata/`
- 提交 Issue、日志或诊断包前请先检查内容；程序导出的诊断 zip 默认不包含 `credentials.json`，但仍可能包含物料编码与配置摘要，请仅在可信范围内分享。
- 请勿在截图、录屏或聊天中暴露真实账号、密码、Cookie、内网地址等信息。

## 凭据使用建议

1. 优先使用环境变量 `MIDEA_GSC_USER` / `MIDEA_GSC_PASS`；
2. 需要保存到文件时，执行 `midea_inspection.exe --encrypt-credentials` 使用当前 Windows 用户的 DPAPI 加密；
3. DPAPI 加密内容与当前电脑/用户绑定，不能直接拷贝到其它电脑；换机请在新机器重新录入或重新加密；
4. 密码输入框复制后 30 秒自动清空剪贴板，窗口失焦自动恢复星号显示。

## 漏洞反馈

如发现安全问题，请勿在公开 Issue 中粘贴凭据、完整日志或业务数据；请通过内部渠道联系维护者，并附上最小复现步骤与已脱敏的信息。