

## 批127（2026-11-14 09:4x，包工头白班接手）dex闸范围+Kotlin guard+控制字符检查工具+已知局限

- **dex闸扫描范围结论**：闸源=srcDir.eachFileRecurse 目录遍历（ile('src/androidTest')）按 .java 后缀过滤——非 gradle source set。当前无 exclude 规则、目录与 gradle 包含范围一致，无误报风险。若未来加 exclude 导致目录有但 gradle 不编，闸会误报 FAIL（safe-guard 行为，可接受）。
- **Kotlin guard（方案 a 工具强制）**：闸内新增 .kt 文件检测→抛 GradleException「闸未覆盖 Kotlin，需扩展扫描器」。当前 androidTest 无 .kt 文件，guard 静默不影响正常构建。
- **已知局限入账**：闸只验源码→dex 方向，反向残留不告警。
- **控制字符检查工具**：仓库根 check_control_chars.py——扫文件控制字符（\x00-\x08,\x0b,\x0c,\x0e-\x1f），有则报错 exit 1。实测正向 PASS / 反向 FAIL（\x0b+\x1f 精确定位）/ 缺失 SKIP。
- 长中文文本写入流程追加步骤：写完跑 python check_control_chars.py <file> 确认无控制字符。
