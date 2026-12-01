import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#eef7f4",
          100: "#d5ebe4",
          200: "#add7ca",
          300: "#7ebca9",
          400: "#4f9b85",
          500: "#2e7f69",
          600: "#1e6553",
          700: "#165243",
          800: "#0d4236",
          900: "#004236",
          950: "#00261f",
        },
      },
    },
  },
  plugins: [],
};

export default config;
