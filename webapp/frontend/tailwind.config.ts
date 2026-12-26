const color = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;
const status = (name: string) => ({ DEFAULT: color(name), hover: color(`${name}-hover`), soft: color(`${name}-soft`), text: color(`${name}-text`) });

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      // Names say what a colour is for. Its light and dark values are in src/app/globals.css.
      colors: {
        canvas: color("canvas"), panel: color("panel"), inset: color("inset"), hover: color("hover"), track: color("track"), well: color("well"), raised: color("raised"),
        line: { DEFAULT: color("line"), strong: color("line-strong") },
        ink: { DEFAULT: color("ink"), 2: color("ink-2"), 3: color("ink-3") },
        accent: status("accent"), good: status("good"), warn: status("warn"), bad: status("bad"),
      },
      borderColor: { DEFAULT: color("line") },
      boxShadow: { pop: "0 1px 2px rgb(0 0 0 / .12), 0 12px 32px rgb(0 0 0 / .2)" },
      fontFamily: {
        sans: ['"Segoe UI Variable Text"', '"Segoe UI"', "system-ui", "-apple-system", "Roboto", "sans-serif"],
        // DIN 1451, the lettering of road signs. Part of Windows; macOS has DIN Alternate.
        display: ["Bahnschrift", '"DIN Alternate"', '"Segoe UI Variable Display"', '"Segoe UI"', "system-ui", "sans-serif"],
        mono: ['"Cascadia Mono"', "Consolas", "ui-monospace", "Menlo", "monospace"],
      },
    },
  },
  plugins: [],
};
