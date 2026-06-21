import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        // AUS FinOps design system — institutional dark palette
        navy: {
          950: "#05080f",
          900: "#080d1a",
          800: "#0d1529",
          700: "#131d35",
          600: "#17213d",
          500: "#1e2d4f",
          400: "#2a3f6b",
        },
        gold: {
          500: "#f59e0b",
          400: "#fbbf24",
          300: "#fcd34d",
          600: "#d97706",
          700: "#b45309",
        },
        slate: {
          text: "#f0f4ff",
          secondary: "#8b96b0",
          muted: "#4a5568",
          border: "rgba(255,255,255,0.08)",
        },
        status: {
          open: "#3b82f6",
          review: "#f59e0b",
          high: "#ef4444",
          critical: "#dc2626",
          resolved: "#10b981",
          escalated: "#8b5cf6",
          pending: "#6b7280",
        },
      },
      fontFamily: {
        display: ["var(--font-cormorant)", "serif"],
        body: ["var(--font-dm-sans)", "sans-serif"],
        mono: ["var(--font-jetbrains-mono)", "monospace"],
      },
      backgroundImage: {
        "grid-pattern":
          "linear-gradient(rgba(255,255,255,0.03) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.03) 1px, transparent 1px)",
        "gold-gradient": "linear-gradient(135deg, #f59e0b 0%, #d97706 100%)",
        "navy-gradient": "linear-gradient(180deg, #080d1a 0%, #0d1529 100%)",
      },
      backgroundSize: {
        "grid-size": "32px 32px",
      },
      boxShadow: {
        "card": "0 1px 3px rgba(0,0,0,0.4), 0 0 0 1px rgba(255,255,255,0.06)",
        "card-hover": "0 4px 16px rgba(0,0,0,0.5), 0 0 0 1px rgba(245,158,11,0.2)",
        "gold-glow": "0 0 20px rgba(245,158,11,0.15)",
      },
      animation: {
        "fade-in": "fadeIn 0.4s ease-out forwards",
        "slide-up": "slideUp 0.4s ease-out forwards",
        "pulse-gold": "pulseGold 2s ease-in-out infinite",
      },
      keyframes: {
        fadeIn: {
          from: { opacity: "0" },
          to: { opacity: "1" },
        },
        slideUp: {
          from: { opacity: "0", transform: "translateY(12px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        pulseGold: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.5" },
        },
      },
    },
  },
  plugins: [],
};

export default config;
