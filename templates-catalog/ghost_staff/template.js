(function () {
  'use strict';
  const {mount, group, rect, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, beat, title, kicker, captions}) => {
    const chalk='#fff2db',black='#181518',rose='#ff947a';
    const type=title(530,405,224,chalk,870,'middle',true);
    return bands(black,rose)+repeat(4,i=>group('translate(0 '+((i-2)*74*(1.52-intro))+')',type,.09+i*.047))+
      type+kicker(540,570,rose)+
      captions({x:120,align:'start',size:81,ink:black,sub:'#44242a',dx:20,dy:0})+
      repeat(32,i=>group('rotate(11 '+(96+i*28)+' 1773)',rect(96+i*28,1707,10,47+(i%4===0?73:14)*beat,black)));
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
