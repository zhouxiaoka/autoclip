(function () {
  'use strict';
  const {mount, line, group, rect, repeat, bands, sans} = window.ACComposition;
  const renderer = mount(({progress, title, kicker, captions}) => {
    const gold='#ffb93d',navy='#101523';
    const lights=repeat(14,i=>group('translate('+(-650+((i*179+progress*1712)%1500))+' '+(472+i*12)+')',
      rect(0,0,462+i*38,i%3?3:8,[gold,'#f8562c','#d2f3ff'][i%3]),.76));
    return bands(navy)+lights+title(82,365,172,'#fff',916,'start',true)+
      line('M86 132H966',gold,2)+kicker(88,197,gold,820,'start')+
      captions({font:sans,x:110,align:'start',size:66,sub:gold,dx:24,dy:0})+
      group('translate(0 1275)',lights);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
