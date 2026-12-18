(function () {
  'use strict';
  const {mount, line, group, dot, repeat, wash, sans} = window.ACComposition;
  const renderer = mount(({intro, progress, title, captions}) => {
    const lime='#fcffc1';
    const contours=repeat(13,i=>group('translate('+(-115+i*14+intro*25)+' '+(i*14-181)+')',
      line('M-100 746C274 770 32 438 206 426S82 1 542 -150',lime,3),.76));
    return wash('#002a31')+contours+title(963,273,163,lime,583,'end',true)+
      group('translate(1080 1920) scale(-.67 -.67)',contours)+
      captions({x:103,align:'start',width:747,font:sans,size:66,sub:lime,dy:6})+
      dot(113,1684,9,lime)+line('M122 1684h'+300*progress,lime,3);
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
