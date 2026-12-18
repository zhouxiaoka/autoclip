(function () {
  'use strict';
  const {mount, rect, repeat, bands, sans} = window.ACComposition;
  const renderer = mount(({intro, progress, title, kicker, captions}) => {
    const black='#171919',silver='#e5e4d9',rust='#8a331a';
    const slits=repeat(17,i=>rect(72+i*55,97,33,110+76*Math.sin(i*.38+intro*2),black));
    return bands(silver)+slits+title(71,503,184,black,925,'start',true)+
      rect(78,557,444*intro,6,rust)+kicker(997,574,rust,422,'end')+
      captions({x:925,align:'end',font:sans,size:68,ink:black,sub:rust,dy:12})+
      repeat(17,i=>rect(72+i*55,1780,33,140,i===Math.floor(progress*17)?rust:black));
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
