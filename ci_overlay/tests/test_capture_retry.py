from __future__ import annotations
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import cv2
import numpy as np
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from platforms.visual_reader import DashboardFrameCapture

def gauge():
    im = np.zeros((331,329,3), dtype=np.uint8)
    c=(164,190)
    cv2.ellipse(im,c,(108,108),0,180,238,(35,45,235),9,cv2.LINE_AA)
    cv2.ellipse(im,c,(108,108),0,238,302,(125,125,125),9,cv2.LINE_AA)
    cv2.ellipse(im,c,(108,108),0,302,360,(245,105,35),9,cv2.LINE_AA)
    t=(round(c[0]+88*math.cos(math.radians(140))),round(c[1]-88*math.sin(math.radians(140))))
    cv2.line(im,c,t,(245,245,245),5,cv2.LINE_AA)
    cv2.circle(im,c,7,(245,245,245),-1,cv2.LINE_AA)
    ok, enc=cv2.imencode(".png",im)
    if not ok: raise RuntimeError("gauge encode failed")
    return enc.tobytes()

class Locator:
    def __init__(self,frame): self.frame=frame
    def screenshot(self,timeout):
        self.frame.calls+=1
        if self.frame.failures:
            self.frame.failures-=1
            if self.frame.on_failure: self.frame.on_failure()
            raise PlaywrightTimeoutError("synthetic transient screenshot timeout")
        return self.frame.image

class Frame:
    def __init__(self,key,image,failures=0,origin=True,on_failure=None):
        self.key,self.image,self.failures=key,image,failures
        self.calls,self.on_failure=0,on_failure
        self.child_frames=[SimpleNamespace(url="https://www.tradingview-widget.com/embed-widget/technical-analysis/",child_frames=[])] if origin else []
    def title(self): return f"platforms-tv-{self.key}"
    def locator(self,_): return Locator(self)

class Page:
    def __init__(self,frames): self.frames=frames

class CaptureRetryTests(unittest.TestCase):
    def setUp(self):
        self.reader=DashboardFrameCapture("http://127.0.0.1:9229","http://127.0.0.1:8765",["15m"])
        self.image=gauge()

    def test_retry_reresolves_recreated_iframe(self):
        page=Page([])
        replacement=Frame("15m",self.image)
        first=Frame("15m",self.image,1,on_failure=lambda:setattr(page,"frames",[replacement]))
        page.frames=[first]
        with patch("platforms.visual_reader.time.sleep",return_value=None):
            result=self.reader._capture_frame_with_retry(page,"15m")
        self.assertEqual(result["status"],"CAPTURED",result)
        self.assertEqual(result["capture_attempts"],2)
        self.assertEqual(result["capture_retry_count"],1)
        self.assertEqual((first.calls,replacement.calls),(1,1))
        self.assertNotIn("image_path",result)

    def test_failure_reason_is_preserved_without_image(self):
        frame=Frame("15m",self.image,3)
        with patch("platforms.visual_reader.time.sleep",return_value=None):
            result=self.reader._capture_frame_with_retry(Page([frame]),"15m")
        self.assertEqual(result["status"],"CAPTURE_INVALID")
        self.assertIn("synthetic transient screenshot timeout",result["reason"])
        self.assertNotIn("image_bytes",result)

    def test_origin_check_remains_fail_closed(self):
        frame=Frame("15m",self.image,origin=False)
        with patch("platforms.visual_reader.time.sleep",return_value=None):
            result=self.reader._capture_frame_with_retry(Page([frame]),"15m")
        self.assertEqual(result["status"],"WIDGET_CONTENT_NOT_READY")
        self.assertEqual(frame.calls,0)

if __name__=="__main__":
    unittest.main()
