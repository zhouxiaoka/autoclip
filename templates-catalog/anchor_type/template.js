(function () {
  'use strict';
  const {mount, rect, gradient} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const yellow='#ffe366';
    return gradient('shade','#090b10','#090b10',0,.98)+rect(0,879,1080,575,'url(#shade)')+
      rect(0,1454,1080,466,'#090b10')+
      captions({x:98,y:1364,size:84,align:'start',ink:'#fff',sub:yellow,dy:21})+
      rect(96,1645,855*intro,4,yellow)+title(98,1740,65,'#fff',504,'start',true)+
      kicker(951,1735,yellow,308,'end');
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
