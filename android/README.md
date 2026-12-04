# 合家 · 家庭版（Android 原生客户端）

基于 **Kotlin + Jetpack Compose + Material 3** 开发的家庭共享客户端（暖杏奶油家庭风），对接云服务器 `hejia-ai` 的 `/api/family/*` 严格权限隔离接口。

## 功能亮点
- **首页（今日家事）**：宝宝暖杏守护卡片（自动计算月龄、下次疫苗/体检提示、快捷 `记体温` / `记用药` / `拍化验单`）、家庭共享待办、家庭共享菜篮子。
- **问小家（家庭隔离 AI）**：语音输入、拍照/相册识别药盒与化验单、一句话记体温/添待办/加菜篮子，严格隔离管理员工作与私密数据。
- **健康（宝宝与家人档案）**：多成员胶囊切换、过敏史与常用医院卡片、疫苗/体温/用药时间轴、支持勾选「4 小时后自动复测提醒」。
- **我的（家庭空间）**：邀请码加入、90 天免重复登录、隐私边界说明、家人名单与一键同步。

## 获取安装包（APK）
1. **自动云端编译（推荐）**：代码推送到 GitHub `main` 分支后，GitHub Actions（`.github/workflows/android-apk.yml`）会自动编译并发布 `hejia-family-debug.apk` 到仓库的 **Actions Artifacts** 与 **Releases (`android-latest`)**，手机直接下载安装即可。
2. **本地编译**：用 Android Studio 打开本 `android/` 目录，或安装 JDK 17 + Gradle 8.9 + Android SDK 35 后执行 `gradle assembleDebug`。
