(function () {
  'use strict';
  const {mount, line, group, rect, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, beat, title, captions}) => {
    const cotton='#ffdf93', brown='#301815';
    const spool=rect(-32,-48,64,96,cotton,12)+rect(-46,-46,92,10,'#fff8d8',4)+
      rect(-46,36,92,10,'#fff8d8',4)+repeat(6,i=>line('M-31 '+(-24+i*10)+'l62 -4',brown,3));
    return wash(brown)+group('translate(141 202) rotate('+(20*intro)+')',spool)+
      title(218,231,102,'#fff7e8',730,'start')+
      line('M129 246C13 376 115 407 190 284Q240 242 374 292',cotton,5)+
      repeat(22,i=>rect(100+40*i,1298,23,5,i<beat*22?cotton:'#946958',2))+
      captions({x:102,align:'start',size:64,sub:cotton,dx:-10,dy:0});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
