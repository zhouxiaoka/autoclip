(function () {
  'use strict';
  const {mount, line, group, rect, dot, repeat, bands, sans} = window.ACComposition;
  const renderer = mount(({intro, progress, title, kicker, captions}) => {
    const mint='#a8ffd8';
    const dial=repeat(91,i=>group('rotate('+(i*2-90)+')',rect(-1,-514,i%5?2:4,i%5?16:40,mint)));
    return bands('#071b20')+group('translate(540 616) rotate('+(7*intro-4)+')',dial)+
      line('M100 610A440 440 0 0 1 980 610','#3b887e',2)+rect(0,625,1080,32,'#071b20')+
      group('translate(540 616) rotate('+(-41+82*progress)+')',dot(0,-440,14,'#fff'))+
      title(540,470,152,'#fff',745,'middle',true)+kicker(540,550,mint)+
      captions({font:sans,ink:mint,size:67,dy:9})+
      line('M285 1770H775',mint)+dot(285+490*progress,1770,8,mint);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
