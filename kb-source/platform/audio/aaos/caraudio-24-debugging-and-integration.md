---
title: AAOS 车载音频 24 · 系统集成与故障定位实战
type: platform-mechanism
status: unreviewed
publish: true
description: 从车载服务、音频策略和线程快照定位错区、音量无效、切歌突变、录音静音和唤醒无声。
date: '2026-10-23'
updated: '2026-12-20'
scope:
  software: android17-release
weight: 24
series: CarAudio
source_verified: '2026-12-09'
tags:
- 故障定位
- 集成验证
- Android
- AAOS
- Audio
- Android 17
url: /android-automotive-os-dev/caraudio/24-debugging-and-integration/
---

# AAOS 车载音频 24 · 系统集成与故障定位实战

后排音乐跑到前排，改了 `car_audio_configuration.xml`，重启后现象不变。即使 `dumpsys` 打印的文件路径与修改位置完全一致，运行中的音区仍可能来自 AudioControl HAL。

## 配置路径和生效来源

`android17-release` 的 [CarAudioService.dump](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#913) 分开打印以下字段。先核对当前运行模式，再比较设备地址。

| 观测结果 | 含义与下一步 |
|---|---|
| `Async init completed? false` | 异步初始化尚未完成。完成后再看 `Async init succeeded?`。关闭异步初始化时没有这两行 |
| `Run in legacy mode? true` | 当前走传统模式。核对动态路由和核心音量开关，勿直接套用多区动态策略 |
| `Configured using audio control? true` 且有 `Car audio configuration path` | 已使用 HAL 音区配置。路径非空也会打印，优先比对 HAL 返回的音区和设备 |
| `Configured using audio control? false` | 结合初始化结果、模式和加载日志判断是否使用 XML。该值本身不能证明 XML 加载成功 |
| `Rely on core audio for routing?` 与 `Rely on core audio for volume?` | 两个开关分别决定路由和音量的核查入口，不能互相推断 |
| 没有 `Audio enabled?` | 这行只在电源监听器存在时打印。缺失不能当作 `false` |

[加载分支](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarAudioService.java#2161) 在功能开关关闭、能力不足、返回空音区或捕获加载异常时可能拿不到 HAL 配置。此时还要有配置路径，才会尝试 XML。配置内容能否通过校验见[服务启动](caraudio-02-startup-and-configuration.md)。

## 在重启播放器之前保存现场

以下是有调试权限时的采集命令。多设备环境在 `adb` 后指定 `-s SERIAL`。各次 dump 独立执行，保存时分别记下起止时间。日志可能含用户与设备标识，共享前先脱敏。

```bash
adb shell dumpsys car_service --list
adb shell dumpsys car_service --services CarAudioService CarPowerManagementService
adb shell dumpsys audio
adb shell dumpsys media.audio_policy
adb shell dumpsys media.audio_flinger
adb shell dumpsys media_session
adb logcat -b all -d -v threadtime
```

[ICarImpl](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/ICarImpl.java#811) 的文本模式支持同查多个服务。加 `--proto` 只能指定一个。出现 `No such service!` 时对照 `--list` 的实际服务名。`logcat -d` 只读出尚在缓冲区内的事件，长时间休眠可能使早期记录丢失。

![同一次操作按时刻对齐应用记录、服务快照和座位上的实际现象。](images/caraudio-24-debugging-and-integration-m01.svg)

`media_session` 的媒体会话描述业务播放状态，不能把它的 token 当成 AudioTrack 的音频会话号。把应用 UID、usage、音频会话、轨道端口与时间一起记录。用 `media.audio_policy` 的输出和设备地址对照 `media.audio_flinger` 中的线程、活动轨道和欠载变化。用户切换或服务重启后重新建立对应关系。

![从活动轨道、实际设备、增益和样本进展缩小播放无声的范围。](images/caraudio-24-debugging-and-integration-m02.svg)

## 五类故障的判别条件

以下是待验证的诊断假设，未在实车复现。

### 两个音乐应用切换时声音突变

对齐旧播放器停止时间、新应用请求焦点的结果和 `dumpsys audio` 中的焦点变化。若旧播放器先自行停止，系统收到焦点请求时已经没有可淡出的活动音频。若仍在播放，查失焦类型、播放器属性和[淡出规则](caraudio-09-ducking-and-fading.md)。系统能淡出旧播放器，也不保证新播放器同步淡入。产品要求交叉淡化时要测两路音频的重叠区间。

### 后排媒体跑到驾驶舱

按[用户和乘员绑定](caraudio-05-zones-users-and-occupants.md)还原目标音区，查共享、镜像和[动态设备切换](caraudio-22-dynamic-devices-and-zone-configs.md)。只给前排用户设置亲和性，后排仍可能命中前排 mix，见[第 06 篇的两条对照用例](caraudio-06-dynamic-routing.md)。若策略已经选中后排总线，检查 patch、DSP 路由和功放通道。分别送两路可辨认信号，记录实际出声的座位。

### 按键改变了索引，响度不变

先确认按键选中的是当前发声组。[CarVolumeGroup.dump](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/service/src/com/android/car/audio/CarVolumeGroup.java#622) 提供音区、配置、组、用户、context 对应地址和限制原因。两次快照若组号相同而音区不同，不能直接比较。目标组正确时，再看 `Reported reasons`、阻断、限幅与 HAL 静音，以及[最终下发的增益](caraudio-12-muting-gain-and-activation.md)。

### 录音已启动，识别结果为空

记录读取量、输入设备、录音配置回调和 `isClientSilenced()`。读到足量的零样本且静音标志为真，查并发录音和隐私状态。标志为假时，核对输入选择与麦克风信号。有有效样本才继续查识别器的采样率和声道约定。详见[录音与隐私](caraudio-17-capture-and-privacy.md)。

### 唤醒后第一次播放无声

分别记录 AUDIO 电源策略放行、用户分配、焦点请求、建轨结果和第一次成功写入的时刻。若第一次建轨失败而第二次成功，比较两次的设备可用性与输出句柄。若两次都写入成功，检查[线程消费与 HAL 计数](caraudio-15-playback-pipeline-and-audio-hal.md)。只有看到服务死亡或重新注册记录，才按相应的[服务恢复路径](caraudio-23-power-and-recovery.md)追查。

## 自动化断言覆盖到哪里

[CarServiceAudioUnitTest](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/Android.bp#485) 中的 [onAudioServerUp_forUserIdAssignments](https://android.googlesource.com/platform/packages/services/Car/+/9f04df65daa8b9a65ee05fd4039fe95446874d76/tests/CarServiceUnitTest/src/com/android/car/audio/CarAudioServiceUnitTest.java#3063) 等待初始化和回调，比较恢复后的音区集合与各区用户。这条断言能发现用户分配丢失，无法判断旧轨道是否继续供数、功放是否解静音。这里只核对了测试源码和命令入口，没有执行设备命令或单测。

## 系列导航

[系列目录](README.md)

[上一篇：电源策略与服务恢复](caraudio-23-power-and-recovery.md)
