# 板子配置：WiFi 热点 + 电脑 brain 服务地址
# 本文件在仓库里是占位值，请改成你自己的热点；也可以参考 config.example.py
# 2.4GHz 热点；HOST 只是发现失败时的兜底，正常会通过 UDP 广播自动发现大脑 IP
SSID = "你的热点名称"
PASS = "你的热点密码"
HOST = "192.168.43.1"
PORT = 8000
# WiFi 发射功率 dBm：20 时连接瞬间峰值电流可能把 USB 供电拉垮导致板子复位，8 更稳
WIFI_TXPOWER = 8
# 连不上已保存 WiFi 时板子开启的配网热点（WPA2 随机密码与 PIN 见板子屏幕）
AP_SSID = "XiaoQianQian-Setup"
AP_IP = "192.168.4.1"
# 板载音量键（小智扩展板 GT-44P：IO38 音量+ / IO39 音量-，按下为低电平）
VOL_UP_PIN = 38
VOL_DOWN_PIN = 39
# 多用户门户设备令牌：留空 = 单用户直连；填网页「我的设备」生成的 token 后自动附带 ?token=
TOKEN = ""
