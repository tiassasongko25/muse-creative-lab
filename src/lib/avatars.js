import managerAvatar from "../avatar-muse-webp/manager.webp";
import rndAvatar from "../avatar-muse-webp/rnd.webp";
import eksekusiAvatar from "../avatar-muse-webp/eksekusi.webp";
import qaAvatar from "../avatar-muse-webp/qa.webp";

import baseHome from "../avatar-muse-webp/Random avatar Home/base.webp";
import flipAlpha from "../avatar-muse-webp/Random avatar Home/flip_alpha_still.webp";
import idleAlpha from "../avatar-muse-webp/Random avatar Home/idle_alpha_still.webp";
import idleLight from "../avatar-muse-webp/Random avatar Home/idle_light_still.webp";
import makingAlpha from "../avatar-muse-webp/Random avatar Home/making_something_alpha_still.webp";
import makingLight from "../avatar-muse-webp/Random avatar Home/making_something_light_still.webp";
import milestoneAlpha from "../avatar-muse-webp/Random avatar Home/milestone_level_up_alpha_still.webp";
import musicAlpha from "../avatar-muse-webp/Random avatar Home/playing_music_alpha_still.webp";
import musicLight from "../avatar-muse-webp/Random avatar Home/playing_music_light_still.webp";
import notesAlpha from "../avatar-muse-webp/Random avatar Home/taking_notes_alpha_still.webp";
import notesLight from "../avatar-muse-webp/Random avatar Home/taking_notes_light_still.webp";
import wakingAlpha from "../avatar-muse-webp/Random avatar Home/waking_alpha_still.webp";
import wakingLight from "../avatar-muse-webp/Random avatar Home/waking_light_still.webp";
import workingAlpha from "../avatar-muse-webp/Random avatar Home/working_alpha_still.webp";
import workingLight from "../avatar-muse-webp/Random avatar Home/working_light_still.webp";

export const ROLE_AVATARS = {
  Manager: managerAvatar,
  RnD: rndAvatar,
  Eksekusi: eksekusiAvatar,
  QA: qaAvatar,
};

export const HOME_MUSE_POOL = [
  { src: makingAlpha, mood: "Meracik ide & konsep visual UGC" },
  { src: notesAlpha, mood: "Mencatat hook & angle terbaik" },
  { src: workingAlpha, mood: "Fokus menyusun brief produksi" },
  { src: milestoneAlpha, mood: "Siap mengeksekusi konten baru" },
  { src: musicAlpha, mood: "Menjaga ritme kreatif studio" },
  { src: flipAlpha, mood: "Eksplorasi perspektif konten segar" },
  { src: wakingAlpha, mood: "Siaga penuh memantau tim" },
  { src: idleAlpha, mood: "Tenang menunggu arahan Pak Bos Tias" },
  { src: baseHome, mood: "Maskot utama Muse Creative Lab" },
  { src: makingLight, mood: "Eksperimen storyboard kreatif" },
  { src: notesLight, mood: "Merapikan catatan riset produk" },
  { src: workingLight, mood: "Menyinkronkan alur 4 peran" },
  { src: musicLight, mood: "Suasana kreatif santai di lab" },
  { src: wakingLight, mood: "Semangat menyambut ide baru" },
  { src: idleLight, mood: "Standby di ruang kendali kreatif" },
];

export function pickNextHomeMuse(previousIndex = -1) {
  if (HOME_MUSE_POOL.length <= 1) return 0;
  let next = Math.floor(Math.random() * HOME_MUSE_POOL.length);
  if (next === previousIndex) {
    next = (next + 1) % HOME_MUSE_POOL.length;
  }
  return next;
}
