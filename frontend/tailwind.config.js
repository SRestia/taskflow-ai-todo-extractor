/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["MiSans", '"Microsoft YaHei"', '"PingFang SC"', "system-ui", "sans-serif"],
      },
      // Readable floor for dense screens: xs 13px, sm 15px (Tailwind defaults are 12px / 14px).
      fontSize: {
        xs: ["0.8125rem", { lineHeight: "1.15rem" }],
        sm: ["0.9375rem", { lineHeight: "1.4rem" }],
      },
      letterSpacing: {
        display: "-0.025em",
        label: "0.14em",
      },
      // Colours live in CSS variables (styles.css) so the day and night themes swap them.
      // One warm neutral family plus three muted signal colours (urgent, attention, calm).
      colors: {
        ink: "rgb(var(--ink) / <alpha-value>)",
        paper: "rgb(var(--paper) / <alpha-value>)",
        cloud: "rgb(var(--cloud) / <alpha-value>)",
        line: "rgb(var(--line) / <alpha-value>)",
        sea: "rgb(var(--sea) / <alpha-value>)",
        saffron: "rgb(var(--saffron) / <alpha-value>)",
        coral: "rgb(var(--saffron) / <alpha-value>)",
        berry: "rgb(var(--berry) / <alpha-value>)",
        steel: "rgb(var(--steel) / <alpha-value>)",
        faint: "rgb(var(--faint) / <alpha-value>)",
        mist: "rgb(var(--mist) / <alpha-value>)"
      },
      borderRadius: {
        DEFAULT: "4px",
        md: "6px",
        lg: "8px",
        xl: "12px",
      },
      boxShadow: {
        panel: "0 24px 48px -28px rgb(var(--shadow) / 0.35)",
        soft: "0 1px 2px rgb(var(--shadow) / 0.05)"
      }
    }
  },
  plugins: [],
};
