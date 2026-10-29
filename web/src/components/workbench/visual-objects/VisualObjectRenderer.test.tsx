import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ArrayObject } from "./ArrayObject";
import { FormulaObject } from "./FormulaObject";
import { TableObject } from "./TableObject";

describe("generic visual object presentation", () => {
  it("renders an unterminated final text group without displaying parser error markup", () => {
    const { container } = render(<FormulaObject object={{ id: "condition", type: "formula",
      latex: String.raw`\text{若第 } i \text{ 个与第 } i+1 \text{ 个元素顺序不对，则交换二者` }} />);
    expect(container.querySelector(".katex-error")).not.toBeInTheDocument();
    expect(container.querySelector(".katex-html")?.textContent).toContain("交换二者");
  });

  it("keeps other invalid mathematics as literal text rather than inventing an expression", () => {
    const { container } = render(<FormulaObject object={{ id: "invalid", type: "formula", latex: String.raw`\frac{1}` }} />);
    expect(container.querySelector(".katex-html")).not.toBeInTheDocument();
    expect(screen.getByText(String.raw`\frac{1}`)).toBeVisible();
  });
  it("visibly identifies constructed array and table examples", () => {
    render(<>
      <ArrayObject object={{ id: "array", type: "array", label: "比较前的教学构造输入", cells: [{ value: 5 }] }} />
      <TableObject object={{ id: "table", type: "table", label: "自拟示例数值，仅示意", headers: ["量"], rows: [["5"]] }} />
    </>);
    expect(screen.getByText("比较前的教学构造输入")).toBeVisible();
    expect(screen.getByText("自拟示例数值，仅示意")).toBeVisible();
    expect(screen.getByRole("table")).toHaveAccessibleName("自拟示例数值，仅示意");
  });
  it("renders LaTeX as formatted mathematics instead of raw commands", () => {
    const { container } = render(
      <FormulaObject object={{ id: "goal", type: "formula", latex: String.raw`a[0] \le a[1] \le \cdots \le a[n-1]` }} />,
    );

    const visibleMath = container.querySelector(".katex-html");
    expect(visibleMath).toBeInTheDocument();
    expect(visibleMath?.textContent).toContain("≤");
    expect(visibleMath?.textContent).toContain("⋯");
    expect(visibleMath?.textContent).not.toContain("\\le");
  });

  it("places array indices in a separate row below the values", () => {
    const { container } = render(
      <ArrayObject object={{
        id: "values",
        type: "array",
        label: "示例数据",
        cells: [{ value: 38 }, { value: 27 }, { value: 43 }],
      }} />,
    );

    expect(screen.getByRole("list", { name: "示例数据" })).toHaveClass("flex-col");
    expect(container.querySelector('[aria-label="数组索引"]')).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
  });
});
