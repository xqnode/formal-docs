# 前端教程约定（Vue + Axios / React）

仅在编写或审查 Vue / React 前端教程及已授权随课源码时读取；用户已定技术栈与接口契约优先。

## Vue + Axios 项目约定

- **SFC 块顺序**：统一按 `template` → `script`（组合式用 `script setup`）→ `style` 排列；局部展示无需补空块。安装运行主线用 `npm`（`CMD201`）。
- **首次接业务接口即分三层**（目录沿用项目既有位置，如 `src/api/` 或 `src/utils/`）：
  1. **公共请求模块**（如 `request.js`）：Axios 实例、基础地址、超时、响应与通用错误转换；
  2. **业务 API 模块**（如 `item.js`）：接收实际业务参数（不写死样例 ID），返回请求结果，不维护页面状态、不弹窗、不吞失败；
  3. **页面/组件**：调用业务函数（保留业务名，不直调 Axios/公共实例/原生 `fetch`）、维护 `loading` 与错误展示（`finally` 结束加载）。只封装当前已实现接口，禁建空请求拦截器。
- **响应与失败只转换一次**：统一 JSON 外层由公共响应拦截器集中校验成功码并提取业务 `data`，页面直接拿到业务对象（严禁一处已拆 `data` 另一处又写 `response.data.data`）；错误分支必须 reject 让调用方进 `catch`，不把 HTTP 错误改判 200，公共层不与页面重复弹同一错误。

### Vue 机械闸门（`frontend_gates.py`）与豁免

`check_notes.py` 默认扫描 `vue` 围栏：
- `FE201` (ERROR)：顶层 `template`/`script`/`style` 倒序；
- `FE202` (ERROR/WARN)：页面直调 Axios/公共请求实例报 ERROR，未证明为业务 API 的 `fetch` 报 WARN；
- `FE203` (WARN)：页面出现双层 `data` 或重复读取后端 `error.response.data.msg`/`message`。

单块豁免（紧邻围栏前）：`<!-- formal-docs: frontend-gate-ignore rules="FE202" reason="..." -->`

## React 教学与排错约定

- **失效现象推 state**：首次引入 `useState` 前用最小对照演示普通局部变量不触发重绘；状态提升从跨组件同步冲突推导，派生值直接渲染期计算，不用 `useState` + `useEffect` 建镜像副本。
- **受控数字表单字符串过渡**：价格/库存等数字输入框在打字期用字符串 state 承接（防小数点或清空被截断），`onSubmit` 先 `event.preventDefault()` 再集中转换与直白校验；复用新增/编辑表单时写清 `editingId` 切换与删除当前编辑项的重置边界。
- **热更新与控制台实测坑**：区分 Vite 编译期页面覆盖报错与 React 运行时白屏（仅控制台可见）；排错分别核对「热更新保存」与「手动刷新页面」（HMR 可能保留旧状态初始值，修复后须提示手动刷新）；控制台连续相同输出会合并计数，不写成「每点一次多一行」。
