/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        forest: '#12372A',
        emerald: '#1D6B50',
        sage: '#B7C9B0',
        ivory: '#F8F7F2',
        charcoal: '#202722',
        gold: '#D6A85F',
      },
      fontFamily: {
        sans: ['Manrope', 'Inter', 'system-ui', 'sans-serif'],
        serif: ['"Playfair Display"', 'Georgia', 'serif'],
      },
      boxShadow: {
        editorial: '0 20px 50px -15px rgba(18, 55, 42, 0.14)',
        card: '0 10px 30px -10px rgba(32, 39, 34, 0.09)',
      },
    },
  },
  plugins: [],
}
