"""Source-qualified bubble-sort questions across three implementations."""

CASES = [
    ("BubbleSort_kotlin", "说明泛型约束、数组参数、length 赋值以及注释声明的排序方向。", [
        ("Kotlin bubbleSort 的类型参数约束为 T : Comparable<T>。", "fun <T : Comparable<T>> bubbleSort(array: Array<T>)"),
        ("Kotlin bubbleSort 的 array 参数声明为 Array<T>。", "bubbleSort(array: Array<T>)"),
        ("Kotlin bubbleSort 将 length 赋为 array.size - 1。", "val length = array.size - 1"),
        ("Kotlin bubbleSort 注释声明按递增顺序排序。", "Sorts the array in increasing order"),
    ]),
    ("BubbleSort_kotlin", "说明外层与内层范围、每轮交换标志初值和提前退出写法。", [
        ("Kotlin bubbleSort 外层范围写作 i in 0..length。", "for (i in 0..length)"),
        ("Kotlin bubbleSort 每轮将 isSwapped 初始化为 false。", "var isSwapped = false"),
        ("Kotlin bubbleSort 内层范围写作 j in 1..length。", "for (j in 1..length)"),
        ("Kotlin bubbleSort 在 !isSwapped 时 break。", "if (!isSwapped) break"),
    ]),
    ("BubbleSort_kotlin", "说明交换分支比较式、标志写入、调用实参和 swapElements 的实际赋值写法，不推断库内部实现。", [
        ("Kotlin bubbleSort 比较 array[j] < array[j - 1]。", "if (array[j] < array[j - 1])"),
        ("Kotlin bubbleSort 在交换分支将 isSwapped 设为 true。", "isSwapped = true"),
        ("Kotlin bubbleSort 调用 swapElements(array, j, j - 1)。", "swapElements(array, j, j - 1)"),
        ("Kotlin swapElements 使用 array[idx2].also 块执行两处数组赋值。", "array[idx1] = array[idx2].also {\n        array[idx2] = array[idx1]\n    }"),
    ]),
    ("bubble_sort_typescript", "说明函数导出形式、输入参数类型、返回类型与末尾返回语句。", [
        ("TypeScript bubbleSort 以 export const 形式导出。", "export const bubbleSort ="),
        ("TypeScript bubbleSort 的 arr 参数声明为 number[]。", "(arr: number[]): number[] =>"),
        ("TypeScript bubbleSort 的返回类型声明为 number[]。", "): number[] => {"),
        ("TypeScript bubbleSort 末尾返回 arr。", "return arr"),
    ]),
    ("bubble_sort_typescript", "说明外层 i 的初值、条件和更新，以及内层 j 的完整控制语句。", [
        ("TypeScript bubbleSort 外层将 i 初始化为 0。", "for (let i = 0; i < arr.length; i++)"),
        ("TypeScript bubbleSort 外层条件为 i < arr.length。", "for (let i = 0; i < arr.length; i++)"),
        ("TypeScript bubbleSort 外层通过 i++ 更新 i。", "for (let i = 0; i < arr.length; i++)"),
        ("TypeScript bubbleSort 内层写作 j=0、j<arr.length-1、j++。", "for (let j = 0; j < arr.length - 1; j++)"),
    ]),
    ("bubble_sort_typescript", "说明相邻交换条件、临时变量声明以及两次数组写回。", [
        ("TypeScript bubbleSort 的交换条件为 arr[j] > arr[j + 1]。", "if (arr[j] > arr[j + 1])"),
        ("TypeScript bubbleSort 将原 arr[j] 保存为 number 类型的 temp。", "const temp: number = arr[j]"),
        ("TypeScript bubbleSort 将 arr[j + 1] 写入 arr[j]。", "arr[j] = arr[j + 1]"),
        ("TypeScript bubbleSort 将 temp 写入 arr[j + 1]。", "arr[j + 1] = temp"),
    ]),
    ("bubble_sort_typescript", "仅复述注释对最佳、最坏、平均复杂度和示例的声明，不作为实测报告或通用证明。", [
        ("TypeScript bubbleSort 注释将最佳复杂度列为 O(n^2)。", "Best\u00a0case\u00a0\u00a0\u00a0-\u00a0\u00a0\u00a0O(n^2)"),
        ("TypeScript bubbleSort 注释将最坏复杂度列为 O(n^2)。", "Worst\u00a0case\u00a0\u00a0-\u00a0\u00a0\u00a0O(n^2)"),
        ("TypeScript bubbleSort 注释将平均复杂度列为 O(n^2)。", "Average\u00a0case\u00a0-\u00a0\u00a0O(n^2)"),
        ("TypeScript bubbleSort 注释示例将 [8,3,5,1,4,2] 对应为 [1,2,3,4,5,8]。", "bubbleSort([8,\u00a03,\u00a05,\u00a01,\u00a04,\u00a02])\u00a0=\u00a0[1,\u00a02,\u00a03,\u00a04, 5, 8]"),
    ]),
    ("bubble_sort_julia", "说明函数数组类型与泛型写法、外层范围、flag 初值以及内层上界。", [
        ("Julia bubble_sort! 接受 Vector{T}，并写有 where {T}。", "function bubble_sort!(array::Vector{T}) where {T}"),
        ("Julia bubble_sort! 外层范围为 i in 1:length(array)。", "for i in 1:length(array)"),
        ("Julia bubble_sort! 每轮将 flag 设为 false。", "flag = false"),
        ("Julia bubble_sort! 内层范围为 j in 1:(length(array)-i)。", "for j in 1:(length(array)-i)"),
    ]),
    ("bubble_sort_julia", "说明比较条件、交换写法、交换标志更新及外层的无交换判断。", [
        ("Julia bubble_sort! 比较 array[j] > array[j+1]。", "if array[j] > array[j+1]"),
        ("Julia bubble_sort! 使用并行赋值交换相邻元素。", "array[j], array[j+1] = array[j+1], array[j]"),
        ("Julia bubble_sort! 交换后将 flag 写为 true。", "flag = true"),
        ("Julia bubble_sort! 在内层结束后检查 !flag。", "if !flag"),
    ]),
    ("bubble_sort_julia", "仅说明无交换分支中的显式返回及该返回的条件，不推断其他文件或运行结果。", [
        ("Julia bubble_sort! 的 !flag 分支执行 return nothing。", "if !flag\n            return nothing\n        end"),
    ]),
]
