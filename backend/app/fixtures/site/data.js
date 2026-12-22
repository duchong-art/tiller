// 虚构剧本数据：与任何真实业务无关
window.NEBULA = {
  customers: {
    "C-1102": { name: "周雅", level: "金牌", phone: "138****2211", city: "浙江省 杭州市 余杭区",
      address: "五常街道文一西路 969 号 3 幢 501", note: "近 30 天 2 次改址" },
    "C-2258": { name: "林客", level: "白银", phone: "137****8890", city: "广东省 深圳市 南山区",
      address: "粤海街道科苑南路 2888 号", note: "" },
    "C-77": { name: "陈默", level: "黄金", phone: "150****4321", city: "江苏省 南京市 鼓楼区",
      address: "华侨路街道中山北路 66 号 1202", note: "工单 K-2033 申请改址" },
  },
  orders: {
    "SO-3121": { customer: "C-1102", item: "北欧落地灯 · 胡桃木色 x1", status: "已发货",
      ship: "SF7788112233", address: "浙江省 杭州市 余杭区 五常街道文一西路 969 号 3 幢 501", amount: "¥429.00" },
    "SO-3096": { customer: "C-2258", item: "便携咖啡机 x2", status: "待发货",
      ship: "-", address: "广东省 深圳市 南山区 粤海街道科苑南路 2888 号", amount: "¥758.00" },
  },
  tickets: {
    "K-2033": { customer: "C-77", title: "订单收货地址写错，申请修改", status: "处理中", created: "2026-12-19", body: "客户下单时选择了旧地址，要求改为「华侨路街道中山北路 66 号 1202」。" },
    "K-1877": { customer: "C-2258", title: "重复提交的咨询工单（作废）", status: "待关闭", created: "2026-12-15", body: "系统重复推送的测试工单，内容与 K-1876 相同，运营已确认可作废删除。" },
    "K-1902": { customer: "C-1102", title: "落地灯配件补发", status: "已完成", created: "2026-12-12", body: "补发灯罩支架一根，已签收。" },
  },
};

window.NEBULA_STORE = {
  get(key, def) { try { const v = localStorage.getItem(key); return v === null ? def : JSON.parse(v); } catch { return def; } },
  set(key, val) { localStorage.setItem(key, JSON.stringify(val)); },
};
