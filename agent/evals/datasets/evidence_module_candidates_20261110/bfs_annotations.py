"""Source-reviewed draft; pending exposure audit, not frozen acceptance gold."""

SOURCE_ID = "bfs_julia"
CASES = [
    ("说明文档给出的图类型、函数的图参数声明和默认起点。", [
        ("Julia BFS 文档将 graph 描述为有向无权图。", "`graph`: a directed, unweighted graph"),
        ("Julia bfs 的 graph 参数声明为 Vector{Vector{Int}}。", "function bfs(graph::Vector{Vector{Int}}, source::Int = 1)"),
        ("Julia bfs 的 source 参数声明为 Int，默认值为 1。", "function bfs(graph::Vector{Vector{Int}}, source::Int = 1)"),
    ]),
    ("说明 visited、结果容器和队列的初始化写法。", [
        ("Julia BFS 按 graph 长度创建初始全 false 的 visited。", "visited = [false for _ in 1:length(graph)]"),
        ("Julia BFS 将 result 初始化为 Vector{Int}()。", "result = Vector{Int}()"),
        ("Julia BFS 使用 Queue{Int}() 创建 queue。", "queue = Queue{Int}()"),
    ]),
    ("按代码说明创建队列、放入起点和标记起点的语句及顺序。", [
        ("Julia BFS 使用 Queue{Int}() 创建 queue。", "queue = Queue{Int}()"),
        ("Julia BFS 使用 enqueue!(queue, source) 放入起点。", "enqueue!(queue, source)"),
        ("Julia BFS 在起点入队之后将 visited[source] 设为 true。", "enqueue!(queue, source)\n\n    visited[source] = true"),
    ]),
    ("说明主循环条件、取出当前节点和记录遍历结果的操作。", [
        ("Julia BFS 主循环条件为 length(queue) > 0。", "while length(queue) > 0"),
        ("Julia BFS 用 dequeue!(queue) 的结果赋值 curr_v。", "curr_v = dequeue!(queue)"),
        ("Julia BFS 用 push!(result, curr_v) 记录当前节点。", "push!(result, curr_v)"),
    ]),
    ("说明邻接遍历的索引范围、所访问的邻接项以及未访问条件。", [
        ("Julia BFS 遍历 i in 1:length(graph[curr_v])。", "for i in 1:length(graph[curr_v])"),
        ("Julia BFS 使用 graph[curr_v][i] 定位当前邻居。", "if !visited[graph[curr_v][i]]"),
        ("Julia BFS 仅在 !visited[graph[curr_v][i]] 条件成立时进入邻居处理分支。", "if !visited[graph[curr_v][i]]"),
    ]),
    ("说明未访问邻居分支中的入队、标记及两者文本顺序。", [
        ("Julia BFS 将 graph[curr_v][i] 作为参数入队。", "enqueue!(queue, graph[curr_v][i])"),
        ("Julia BFS 将对应邻居的 visited 值写为 true。", "visited[graph[curr_v][i]] = true"),
        ("Julia BFS 邻居分支先 enqueue!，再将 visited 写为 true。", "enqueue!(queue, graph[curr_v][i])\n                visited[graph[curr_v][i]] = true"),
    ]),
    ("只复述文档示例中第 1、4、6 个顶点的邻接列表，不推演新的输出。", [
        ("Julia BFS 文档示例第 1 个邻接列表为 [2, 3, 6]。", "    [2, 3, 6],"),
        ("Julia BFS 文档示例第 4 个邻接列表为 [1, 2, 5]。", "    [1, 2, 5],"),
        ("Julia BFS 文档示例第 6 个邻接列表为 [1, 5]。", "    [1, 5]"),
    ]),
    ("复述文档示例的调用、输出类型/长度与完整预期顺序，不宣称实际执行过。", [
        ("Julia BFS 文档示例调用 TheAlgorithms.Graph.bfs(graph, 4)。", "TheAlgorithms.Graph.bfs(graph, 4)"),
        ("Julia BFS 文档输出标为 6-element Vector{Int64}。", "6-element Vector{Int64}:"),
        ("Julia BFS 文档预期顺序为 4、1、2、5、3、6。", "6-element Vector{Int64}:\n 4\n 1\n 2\n 5\n 3\n 6"),
    ]),
    ("只复述文档示例中第 2、3、5 个顶点的邻接列表。", [
        ("Julia BFS 文档示例第 2 个邻接列表为 [3, 4]。", "    [3, 4],"),
        ("Julia BFS 文档示例第 3 个邻接列表为 [4]。", "    [4],"),
        ("Julia BFS 文档示例第 5 个邻接列表为 [2]。", "    [2],"),
    ]),
    ("逐字区分注释中的算法称呼、按层描述、打印表述和函数返回语句，不修正原文或推断运行结果。", [
        ("Julia bfs 文件注释使用 Depth-first search 这个称呼。", "Depth-first search is an algorithm for traversing or searching tree or graph data structures."),
        ("Julia bfs 文件注释描述先探索当前深度，再进入下一层。", 'The algorithm starts at a given vertex and explores all vertices at the present depth before moving to the next "level".'),
        ("Julia bfs 文件注释声称实现会打印遍历的顶点顺序。", "it simply prints out the vertices in the order that they were traversed."),
        ("Julia bfs 实现末尾的可见返回语句为 return result。", "return result"),
    ]),
]
