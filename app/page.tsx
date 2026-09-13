export default function Home() {
  return (
    <main className="planner-shell">
      <iframe
        className="planner-frame"
        src="/planner.html"
        title="西交通识选课手册"
      />
      <noscript>
        <p className="noscript-message">
          此应用需要 JavaScript。你也可以直接打开
          <a href="/planner.html">通识选课手册</a>。
        </p>
      </noscript>
    </main>
  );
}
