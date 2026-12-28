<template>
<svg viewBox="0 0 640 220" preserveAspectRatio="none" aria-hidden="true" class="wave">
 <defs><linearGradient id="ink"><stop stop-color="#9d86ff" stop-opacity="0"/><stop offset=".35" stop-color="#a88bff"/><stop offset=".66" stop-color="#6544ff"/><stop offset=".86" stop-color="#55acff"/><stop offset="1" stop-color="#66bdff" stop-opacity="0"/></linearGradient></defs>
 <g fill="none" stroke="url(#ink)" stroke-width=".95">
  <path v-for="i in 58" :key="i" :opacity=".32+i*.007" :d="`M0 ${145+i*.45} C 155 ${130-i*2.3}, 174 ${235-i*2.4}, 306 ${116+i*.65} S 466 ${-32+i*3.3}, 650 ${105-i*.7}`"/>
  <path v-for="i in 25" :key="-i" opacity=".26" :d="`M0 115 Q 130 ${215-i*3} 299 ${99+i*2} T 650 ${160-i*5}`"/>
 </g>
</svg></template>
