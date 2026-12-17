/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        industrial: {
          canvas: "#0A0D12",
          surface: "#131820",
          elevated: "#1A212C",
          border: "#263040",
          muted: "#8B98AB",
          text: "#E6ECF5",
        },
        roulette: {
          red: "#DC2626",
          black: "#181C22",
          blackBorder: "#4B5563",
          green: "#15803D",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "Consolas", "Monaco", "monospace"],
      },
    },
  },
  plugins: [],
};
