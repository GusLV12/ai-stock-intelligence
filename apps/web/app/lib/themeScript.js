export const THEME_KEY = "asi-theme";

/** Color de la barra del teléfono: el mismo fondo que --bg en globals.css. */
export const BAR_COLORS = { light: "#f4f5f9", dark: "#0b0c12" };

/** Corre antes del primer pintado (layout.js) para que no se vea el tema equivocado al cargar. */
export const THEME_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");if(t==="light"||t==="dark"){document.documentElement.dataset.theme=t;var m=document.createElement("meta");m.id="theme-bar";m.name="theme-color";m.content=t==="dark"?"${BAR_COLORS.dark}":"${BAR_COLORS.light}";document.head.prepend(m)}}catch(e){}`;
