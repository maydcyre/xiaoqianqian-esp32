# 板子配置：WiFi 热点 + 电脑 brain 服务地址
# 2.4GHz 热点；HOST 随便填也可，板子会通过 UDP 广播自动发现电脑 IP
SSID = "你的热点名称"
PASS = "你的热点密码"
HOST = "192.168.43.1"
PORT = 8000
# WiFi 发射功率 dBm：20 时连接瞬间峰值电流可能把 USB 供电拉垮导致板子复位，8 更稳
WIFI_TXPOWER = 8
