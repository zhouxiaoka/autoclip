(function () {
  'use strict';
  const {mount, group, rect, dot, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const red='#fe5c44', canvas='#ffedbd';
    const type=title(97,330,199,canvas,845,'start',true);
    return wash('#160c27') + group('translate('+(-10-40*(1-intro))+' 8)',title(97,330,199,red,845,'start',true))+
      type + kicker(99,126,canvas,630,'start')+
      repeat(2,i=>dot(926+i*20,109,20,'none',i?canvas:red,5))+
      group('rotate(-2 540 1470)',rect(-40,1295,1180,413,red)+rect(-40,1310,1171,409,canvas))+
      captions({x:110,align:'start',size:74,ink:'#20182c',sub:'#9d271d',dx:23,dy:0});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
