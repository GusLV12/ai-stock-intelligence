"use client";

import { MotionConfig, motion } from "motion/react";

// Contenido siempre visible: el movimiento acompaña el cambio, no retrasa las cifras.
export function MotionProvider({ children }) {
  return <MotionConfig reducedMotion="user" transition={{ duration: 0.22, ease: [0.23, 1, 0.32, 1] }}>{children}</MotionConfig>;
}

export function MotionPanel({ children, className, ...props }) {
  return (
    <motion.div className={className} initial={{ opacity: 0.6, y: 6 }}
      animate={{ opacity: 1, y: 0 }} {...props}>{children}</motion.div>
  );
}
