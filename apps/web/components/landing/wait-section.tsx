/** One illustrative run split into waiting, working and unmeasured time. */
export function WaitSection() {
  return (
    <section className="lv-section" aria-labelledby="lv-wait-title">
      <h2 id="lv-wait-title" className="lv-h2">
        A slow run is not always a busy run.
      </h2>
      <p className="lv-p">
        On a stopwatch, waiting for a worker and working look the same.
        AgentWatch keeps them apart, so you fix the part that is actually slow.
      </p>
      <div className="lv-split">
        <div
          className="lv-split-bar"
          role="img"
          aria-label="An example run: 46% queue wait, 38% execution, 16% not measured"
        >
          <i className="lv-queue" />
          <i className="lv-exec" />
          <i className="lv-unmeasured" />
        </div>
        <ul className="lv-split-key">
          <li style={{ "--swatch": "var(--lv-amber)" } as React.CSSProperties}>
            <h3>Queue wait</h3>
            <p>Time between a step being ready and a worker starting it.</p>
          </li>
          <li style={{ "--swatch": "var(--lv-green)" } as React.CSSProperties}>
            <h3>Execution</h3>
            <p>Wall time the step ran for, once it had started.</p>
          </li>
          <li
            style={
              { "--swatch": "var(--lv-unmeasured)" } as React.CSSProperties
            }
          >
            <h3>Not measured</h3>
            <p>
              Time no reading covers. It is drawn as a gap, never counted as
              zero.
            </p>
          </li>
        </ul>
        <p className="lv-note">
          Illustrative proportions for one made-up run. Your own runs show their
          recorded values.
        </p>
      </div>
    </section>
  );
}
