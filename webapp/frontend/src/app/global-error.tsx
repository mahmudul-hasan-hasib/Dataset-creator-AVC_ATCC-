"use client";

/** Last resort: the app shell itself crashed, so nothing from it can be used here. */
export default function GlobalError({ error }: { error: Error }) {
  return (
    <html lang="en">
      <body style={{ colorScheme: "light dark", fontFamily: "system-ui, sans-serif", padding: 48 }}>
        <h1>Frame Extractor stopped working</h1>
        <p>{error.message}</p>
        <p>Running extraction jobs are not affected.</p>
        <button onClick={() => window.location.reload()}>Reload the app</button>
      </body>
    </html>
  );
}
