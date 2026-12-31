# 无风扇工业网关与挤压型材机箱

[样机生成器](../scripts/industrial_demo.py)生成中空散热型材、前后端板和接口组件。前板上的插座、孔位和文字按插接面观察方向排列。背面按封闭端盖建模。尺寸、材料及丝印按外观拟定，保留 `proxy`、`proposal` 和未审阅状态。模型不含电路板、电气连接及热设计结论。

## 按同一截面生成壳体与端板

单位为毫米。前板外表面中心的正下方为原点，X 向右，Y 指向后板，Z 向上。前板占 Y = 0 至 3，型材占 Y = 3 至 147，后板占 Y = 147 至 150。拆解时前板沿 −Y 移出，后板沿 +Y 移出，插座和紧固件随所属端板移动。

```json
{
  "type": "component", "kind": "extrudedEnclosure", "finish": "anodized",
  "size": [184, 144, 50], "wall": 3, "land": 10,
  "endProfile": {"rise": 12, "shoulder": 7.5, "flare": 5},
  "top": [14, 1.65, 0.32], "side": [10, 7.8, 1.4], "spine": [14.2, 5.5, 1.9],
  "bores": [[-86,-21,3.2],[-86,20,3.2],[86,-21,3.2],[86,20,3.2]],
  "guides": [[-1,2.1,3],[8,2.1,3]]
}
```

| 参数 | 几何含义 |
| --- | --- |
| `size` | 基体宽度、挤压长度、基体高度。外伸侧鳍和上部凸起另计。样例含鳍片的壳体宽 199.6、高 62 |
| `endProfile` | 上部抬升、肩部宽度、外缘扩展量。前后 `panel` 使用同一组数值和基体宽高，孔位相对基体中心 |
| `top` | 每侧鳍片数、根部厚度、波纹振幅。振幅取 0 生成直鳍 |
| `side` | 单侧数量、伸出长度、根部厚度。数量取 0 取消侧鳍 |
| `spine` | T 形筋的横梁宽度、立筋宽度和横梁厚度 |
| `wall`、`land` | 壁厚及四角留料宽度。角部纵孔必须完整落在留料区内 |
| `bores`、`guides` | 纵孔按局部 X、Z、直径定义。对称板槽按局部 Z、槽高和内伸量定义。槽位须避开角部留料 |

装配规则 `{"type":"extrudedCase","parts":["chassis","frontPanel","backPanel"]}` 按顺序引用壳体、前板和后板。规则检查两端的安装方向、贴合平面、共用截面及 `feature: "fastener"` 孔心和孔径。端板孔避让、螺钉锥面接触和零件间干涉通过[实体检查](solid-checks.md)另行核对。型材导槽不代表已确定的板厚或层数。

## 接口与丝印

| 从左到右 | 目录件及安装方向 |
| --- | --- |
| SIM | 带指槽的 `sim_slot` |
| LAN1、LAN2 | 两只独立 `rj45`，各保留指示灯窗 |
| UART2 | `terminal_2x5`，两侧各有两个锁紧孔。下方两行五列印字仅作排版示例，未核实针序 |
| HDMI | `hdmi_a` 绕 Y 轴旋转 90°，切口随件旋转 |
| DC_IN | `terminal_2_lock`，两侧为锁紧孔 |
| Type-C | `usb_c_24` 参数件。实际触点数、传输速率和供电能力待实物资料确认 |

下方四个直径 6.5 的孔分别标记 5G、5G、WIFI、WIFI。默认 `--antenna empty` 使用 `reserved` 预留孔。选择 `capped` 后安装堵头，选择 `sma` 后安装四个可选取的插座。三种配置共用孔心和孔径。丝印采用[端板字形与表格](panel-ink.md)，不写入 STEP 或电气映射。可选的[钥匙孔底板](ipc-mounting.md)由 `--mount` 单独启用。

## 复现与检查

从 Skill 根目录运行，各阶段输出到新目录。图源深度参数 `--depth` 包含两块端板，示例支持 75 至 300 mm。

```bash
cad="$(python3 -B scripts/hardware.py workspace --path cad)"
blender="$(python3 -B scripts/hardware.py workspace --path blender)"
python3 -B scripts/industrial_demo.py .local/projects/industrial/src
python3 -B scripts/hardware.py check .local/projects/industrial/src --strict
"$cad/bin/python" -B scripts/hardware.py build .local/projects/industrial/src --strict \
  --assembly-fit --interference --step --viewer --out .local/projects/industrial/final
"$blender/bin/python" -B scripts/views.py --input .local/projects/industrial/final \
  --out .local/projects/industrial/images --views assembly panel pinout --width 3840 --samples 24
python3 -B scripts/hardware.py audit .local/projects/industrial/final --project .local/projects/industrial/src
```

[截面和装配回归](../tests/test_extrusion.py)覆盖三种天线方案、三档细节、错误孔位、交叉侧鳍及导槽几何。整机使用透视投影，端板与针位特写使用[正交投影](views.md)。对照照片时以面板正视图检查开孔、文字和竖装接口方向，以斜视图检查挤压方向与端盖配合。
