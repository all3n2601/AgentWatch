import Link from "next/link";

/** The first-run steps, as Settings > SDK gives them to a signed-in member. */
export function ConnectSection() {
  return (
    <section className="lv-section" aria-labelledby="lv-connect-title">
      <div className="lv-connect">
        <div>
          <h2 id="lv-connect-title" className="lv-h2">
            Record a first run in a few minutes.
          </h2>
          <p className="lv-p">
            Sign in, download the Python package from Settings, set two
            variables and run the example. The run appears on your Home as soon
            as it is recorded.
          </p>
          <div className="lv-actions">
            <Link href="/login" className="lv-button" data-primary>
              Sign in
            </Link>
          </div>
        </div>
        <pre className="lv-code" aria-label="First-run commands" tabIndex={0}>
          <code>
            <span># from Settings &gt; SDK</span>
            {"\n"}pip install ./agentwatch_sdk-&lt;version&gt;.whl
            {"\n\n"}
            <span># your administrator gives you both values</span>
            {"\n"}export AGENTWATCH_API_URL=https://&lt;worker-address&gt;
            {"\n"}export AGENTWATCH_API_KEY=aw_live_...
            {"\n\n"}python record_run.py
          </code>
        </pre>
      </div>
    </section>
  );
}
