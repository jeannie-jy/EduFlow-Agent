"""Implementation-qualified source claims, not universal algorithm guarantees."""

CASES = [
    ("dijkstra_julia", "说明文档给出的图类型、prev 含义、源点约定和不可达约定。", [
        ("Julia Dijkstra 文档的输入是带弧权的有向图。", "a directed graph with weights on the arcs"),
        ("Julia Dijkstra 文档用 prev 存储到达各顶点的弧的来源。", "a vector `prev` which stores the source of the\narc that arrives at each vertex"),
        ("Julia Dijkstra 文档约定源点 distance 和 prev 均为 0。", "distance[source] = prev[source] = 0"),
        ("Julia Dijkstra 文档约定不可达顶点 distance 和 prev 均为 -1。", "distance[v] = prev[v] = -1"),
    ]),
    ("dijkstra_julia", "说明距离、前驱、访问标志和堆的初始化语句。", [
        ("Julia Dijkstra 的 distance 初始填充值为 typemax(Int)。", "distance::Vector{Int} = fill(typemax(Int), length(graph))"),
        ("Julia Dijkstra 的 prev 初始填充值为 -1。", "prev::Vector{Int} = fill(-1, length(graph))"),
        ("Julia Dijkstra 的 visited 使用 falses(length(graph))。", "visited::Vector{Bool} = falses(length(graph))"),
        ("Julia Dijkstra 的 pq 类型写作 MinHeap{Tuple{Int,Int}}。", "pq = MinHeap{Tuple{Int,Int}}()"),
    ]),
    ("dijkstra_julia", "说明源点距离、源点前驱标记、初始堆记录和循环条件。", [
        ("Julia Dijkstra 将 distance[source] 写为 0。", "distance[source] = 0"),
        ("Julia Dijkstra 将 prev[source] 写为 0 以标记源点。", "prev[source] = 0 # to mark the source"),
        ("Julia Dijkstra 初始向 pq 放入 (0, source)。", "push!(pq, (0, source))"),
        ("Julia Dijkstra 的循环条件为 !isempty(pq)。", "while !isempty(pq)"),
    ]),
    ("dijkstra_julia", "说明出堆解包、访问过的节点处理、访问标记和邻接项解包。", [
        ("Julia Dijkstra 用 dv, v 解包 pop!(pq)。", "dv, v = pop!(pq)"),
        ("Julia Dijkstra 在 visited[v] 为真时 continue。", "visited[v] && continue"),
        ("Julia Dijkstra 未跳过时将 visited[v] 设为 true。", "visited[v] = true"),
        ("Julia Dijkstra 从 graph[v] 解包 (u, dvu)。", "for (u, dvu) in graph[v]"),
    ]),
    ("dijkstra_julia", "说明松弛的完整条件与分支内距离、前驱和堆记录更新。", [
        ("Julia Dijkstra 松弛条件为 !visited[u] 且 dv+dvu 小于 distance[u]。", "if !visited[u] && dv + dvu < distance[u]"),
        ("Julia Dijkstra 将 distance[u] 写为 dv+dvu。", "distance[u] = dv + dvu"),
        ("Julia Dijkstra 将 prev[u] 写为 v。", "prev[u] = v"),
        ("Julia Dijkstra 更新后向 pq 放入 (distance[u], u)。", "push!(pq, (distance[u], u))"),
    ]),
    ("dijkstra_julia", "说明最终不可达值处理、返回的两项，以及 get_dijkstra_path 的空路径判断和回溯返回步骤。", [
        ("Julia Dijkstra 结束时将 distance 中的 typemax(Int) 替换为 -1。", "replace!(distance, typemax(Int) => -1)"),
        ("Julia Dijkstra 返回 distance, prev。", "return distance, prev"),
        ("Julia 路径函数将 path 初始化为 Int[]。", "path = Int[]"),
        ("Julia 路径函数在 tree[dest] == -1 时直接返回当前 path。", "tree[dest] == -1 && return path"),
        ("Julia 路径函数回溯条件为 dest != 0。", "while dest != 0"),
        ("Julia 路径函数回溯时把 dest 加入 path。", "push!(path, dest)"),
        ("Julia 路径函数用 tree[dest] 更新 dest。", "dest = tree[dest]"),
        ("Julia 路径函数返回 reverse!(path)。", "return reverse!(path)"),
    ]),
    ("dijkstra_typescript", "说明 PriorityQueue 的导入位置以及图、起点和返回值的类型声明。", [
        ("TypeScript Dijkstra 从 ../data_structures/heap/heap 导入 PriorityQueue。", "import { PriorityQueue } from '../data_structures/heap/heap'"),
        ("TypeScript Dijkstra 的 graph 参数声明为 [number, number][][]。", "graph: [number, number][][]"),
        ("TypeScript Dijkstra 的 start 参数声明为 number。", "start: number"),
        ("TypeScript Dijkstra 的返回类型声明为 number[]。", "): number[] => {"),
    ]),
    ("dijkstra_typescript", "只按构造器实参说明队列的键回调、容量实参、比较回调和初始插入记录，不推断堆内部实现。", [
        ("TypeScript Dijkstra 队列的第一个回调返回 a[0]。", "return a[0]"),
        ("TypeScript Dijkstra 向队列构造器传入 graph.length。", "    graph.length,"),
        ("TypeScript Dijkstra 的比较回调返回 a[1] < b[1]。", "return a[1] < b[1]"),
        ("TypeScript Dijkstra 初始插入 [start, 0]。", "priorityQueue.insert([start, 0])"),
    ]),
    ("dijkstra_typescript", "说明距离数组初始化、起点距离赋值、循环条件以及如何取得当前节点。", [
        ("TypeScript Dijkstra 将 distances 初始化为 graph.length 项 Infinity。", "const distances = Array(graph.length).fill(Infinity)"),
        ("TypeScript Dijkstra 将 distances[start] 写为 0。", "distances[start] = 0"),
        ("TypeScript Dijkstra 主循环条件为 priorityQueue.size() > 0。", "while (priorityQueue.size() > 0)"),
        ("TypeScript Dijkstra 通过 priorityQueue.extract()[0] 得到 node。", "const node = priorityQueue.extract()[0]"),
    ]),
    ("dijkstra_typescript", "说明邻接项解包、候选距离、比较条件、increasePriority 的实际实参、距离写回和最终返回，不替换源码写法。", [
        ("TypeScript Dijkstra 从 graph[node] 的元素解包 child, weight。", "graph[node].forEach(([child, weight]) => {"),
        ("TypeScript Dijkstra 计算 new_distance = distances[node] + weight。", "const new_distance = distances[node] + weight"),
        ("TypeScript Dijkstra 使用 new_distance < distances[child] 作为更新条件。", "if (new_distance < distances[child])"),
        ("TypeScript Dijkstra 的实际更新调用为 increasePriority(child, [child, weight])。", "priorityQueue.increasePriority(child, [child, weight])"),
        ("TypeScript Dijkstra 随后将 distances[child] 写为 new_distance。", "distances[child] = new_distance"),
        ("TypeScript Dijkstra 最终返回 distances。", "return distances"),
    ]),
]
