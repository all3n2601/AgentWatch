const PRINCIPLES = [
  {
    title: "Measured stays measured.",
    text: "Queue delay, execution wall time and process CPU time are separate readings. They are never blended into one score.",
  },
  {
    title: "Estimates say they are estimates.",
    text: "When a number is attributed rather than measured, the page names the method, its version and what it cannot tell you.",
  },
  {
    title: "Missing is not zero.",
    text: "A reading that never arrived shows as unavailable. A step that really took no time shows as zero. The two never look alike.",
  },
] as const;

export function PrinciplesSection() {
  return (
    <section className="lv-section" aria-labelledby="lv-principles-title">
      <h2 id="lv-principles-title" className="lv-h2">
        Numbers you can argue from.
      </h2>
      <ul className="lv-principles">
        {PRINCIPLES.map((principle) => (
          <li key={principle.title} className="lv-principle">
            <h3>{principle.title}</h3>
            <p>{principle.text}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
