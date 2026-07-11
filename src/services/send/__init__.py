"""发送服务内部实现包。

按职责拆分出站发送逻辑：
- hooks: Hook 规格注册与调用
- builders: 出站消息构造与组件序列
- post_send: 发送成功后的回执、写库与副作用
- pipeline: Platform IO 发送管线
- api: 面向业务的发送入口（文本/图片/表情/自定义）
"""
