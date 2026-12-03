import type { Config } from "tailwindcss";

/**
 * Tailwind CSS configuration for BodyShift PWA (T005, polished in T138).
 *
 * Brand tokens map to perceptually uniform OKLCH CSS variables defined in
 * `src/index.css` (`#7 OKLCH`) so equal lightness steps look visually uniform
 * while preserving Tailwind's `/alpha` opacity modifier syntax and WCAG 2.1 AA
 * contrast (`>= 4.5:1` for text, `>= 3:1` for UI boundaries).
 */
const config: Config = {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "oklch(var(--brand-50) / <alpha-value>)",
          100: "oklch(var(--brand-100) / <alpha-value>)",
          200: "oklch(var(--brand-200) / <alpha-value>)",
          300: "oklch(var(--brand-300) / <alpha-value>)",
          400: "oklch(var(--brand-400) / <alpha-value>)",
          500: "oklch(var(--brand-500) / <alpha-value>)",
          600: "oklch(var(--brand-600) / <alpha-value>)",
          700: "oklch(var(--brand-700) / <alpha-value>)",
          800: "oklch(var(--brand-800) / <alpha-value>)",
          900: "oklch(var(--brand-900) / <alpha-value>)",
          950: "oklch(var(--brand-950) / <alpha-value>)",
        },
      },
      transitionDuration: {
        snappy: "160ms",
        modal: "220ms",
      },
      transitionTimingFunction: {
        snappy: "cubic-bezier(0.22, 1, 0.36, 1)",
        milestone: "cubic-bezier(0.34, 1.38, 0.64, 1)",
      },
    },
  },
  plugins: [],
};

export default config;
