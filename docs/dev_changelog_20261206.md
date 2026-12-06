
## 批205（2026-12-06 10:35 · zcode-包工头（套餐））——手机端「为什么只用云端」说明卡（每次打开都弹＋两动作）

**口径（老板 2026-12-06 改）**：不是只弹一次——**每次打开 App 都弹**（启动后 800ms，界面已出、不等连接）；卡片两动作：「知道了」只关这次下次还弹、「不再提醒」写 xj3_cloud_explain_muted 永久不自动弹；设置页（连接设置尾）留「为什么手机版只用云端」入口随时重看；底部滑出非模态不挡聊天；文案三段固定。
**实现**：mobile_app.js——showCloudExplainCard（底部滑出卡：标题+三段文案+设置提示+知道了+不再提醒）/maybeShowCloudExplain（muted 门）/init 尾部 setTimeout(maybeShowCloudExplain, 800)/renderSettingsPanel 尾部入口按钮/双函数导出 __xj3Mobile。
**验证**：tests/test_cloud_explain.py 9/9（静态锚 7：双动作/启动触发在 init 不挂连接/设置入口/三段文案/非模态无遮罩；node 桩 3 场景：首启弹+muted 不弹+设置直驱可重看）；十六文件全量 **225 passed / 6 skipped**；出包 v1.0.4.15 四闸＋闸五 PASS（sha256 见解包输出），解包八项特征码全在包内。
**挂账（如实）**：模拟器四条验收（首启弹/重启仍弹/点不再提醒后不弹/设置可重看）由秘书在模拟器跑；真机体验待老板日常使用观察。
