import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: {
          50: "#fdfbf6",
          100: "#f8f3e8",
          200: "#efe4d1",
          300: "#e2d0b5",
          400: "#cdb691",
        },
        ink: {
          400: "#79716a",
          500: "#635b53",
          600: "#4e4740",
          700: "#3b352f",
          800: "#2a2521",
          900: "#1d1915",
        },
        ember: {
          50: "#fdf6ec",
          100: "#f8e8cd",
          300: "#e5b97f",
          500: "#c07a2c",
          600: "#a8631f",
          700: "#8a4f1b",
          900: "#5b3412",
        },
        jade: {
          50: "#eef7f3",
          100: "#d5ebe1",
          500: "#167a62",
          600: "#0f6652",
          700: "#0c5142",
          900: "#07352b",
        },
        clay: {
          50: "#fbf0ec",
          500: "#b4593b",
          600: "#94442b",
        },
      },
      fontFamily: {
        sans: ["\"Segoe UI\"", "system-ui", "-apple-system", "sans-serif"],
        display: ["Georgia", "\"Times New Roman\"", "serif"],
        mono: ["\"Cascadia Code\"", "Consolas", "\"SFMono-Regular\"", "monospace"],
      },
      boxShadow: {
        card: "0 1px 2px rgba(29, 25, 21, 0.06), 0 8px 24px -18px rgba(29, 25, 21, 0.35)",
      },
    },
  },
  plugins: [],
};

export default config;
