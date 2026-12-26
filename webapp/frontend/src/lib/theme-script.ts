export const THEME_KEY = "theme";

/** Runs in <head> before the first paint, so the page never flashes in the wrong colours. */
export const themeScript = `try{var t=localStorage.getItem("${THEME_KEY}");if(t?t==="dark":matchMedia("(prefers-color-scheme: dark)").matches)document.documentElement.classList.add("dark")}catch(e){}`;
