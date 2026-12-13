export const THEME_KEY = "asi-theme";

/** Corre antes del primer pintado (layout.js) para que no se vea el tema equivocado al cargar. */
export const THEME_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch(e){}`;
