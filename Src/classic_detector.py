#i think this file is useless as its imported nowhere


import cv2
import numpy as np
from .skinDetect import SkinDetector
from .params import load_parameters
from .hand_utils import elliptical_kernel, clean_hand_mask, find_convexity_defects

params = load_parameters()
camera, tracking = params["camera"], params["tracking"]

SEED_DILATE = tracking["seed_dilate"]
SKIN_CLOSE = tracking["skin_close"]
MIN_AREA = tracking["min_area"]
OUTLINE_SIGMA = tracking["outline_sigma"]
JOIN_K = tracking["join_k"]

K_SEED = elliptical_kernel(SEED_DILATE)
K_SKIN = elliptical_kernel(SKIN_CLOSE)
K_JOIN = elliptical_kernel(JOIN_K)


def clean_hand_contour(mask):
    """Fill enclosed holes, close small gaps, and smooth edges (used by HandGate)."""
    return clean_hand_mask(mask, join_kernel=K_JOIN, blur_k=3)


def smooth_contour(cnt, sigma):
    """Circular Gaussian smoothing of contour points (removes pixel jaggies)."""
    pts = cnt[:, 0, :].astype(np.float32)
    r = int(3 * sigma)
    if len(pts) <= 2 * r + 2:
        return cnt
    k = cv2.getGaussianKernel(2 * r + 1, sigma).ravel()
    padded = np.concatenate([pts[-r:], pts, pts[:r]])      # wrap around
    x = np.convolve(padded[:, 0], k, mode="valid")
    y = np.convolve(padded[:, 1], k, mode="valid")
    return np.stack([x, y], axis=1).round().astype(np.int32).reshape(-1, 1, 2)


def main():
    cap = cv2.VideoCapture(camera["index"])
    cap.set(cv2.CAP_PROP_AUTO_WB, 1 if camera["auto_white_balance"] else 0)
    cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75 if camera["auto_exposure"] else 0.25)   # V4L2: 0.25 manual, 0.75 auto
    detector = SkinDetector()
    backSub = cv2.createBackgroundSubtractorMOG2(history=tracking["motion_history"], varThreshold=tracking["motion_var_threshold"], detectShadows=False)


    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame = cv2.flip(frame, 1)
        blur = cv2.GaussianBlur(frame, (tracking["blur_kernel"], tracking["blur_kernel"]), 0)

        # ---- the two raw cues ----
        skin, _ = detector.process(blur)
        motion = backSub.apply(blur, learningRate=-1)

        # ---- motion minor preprocessing ----
        seed = cv2.dilate(motion, K_SEED)

        # ---- skin with motion ----
        skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, K_SKIN)
        combined = cv2.bitwise_and(skin, seed)

        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, K_SKIN)
        combined = clean_hand_mask(combined, join_kernel=K_JOIN, blur_k=3)
    
        contours, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)


        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < MIN_AREA:
                            continue  # skip speckle
            cnt=smooth_contour(cnt,OUTLINE_SIGMA)
            M = cv2.moments(cnt)
            cy = int(M["m01"] / M["m00"]) if M["m00"] > 0 else 0
            if M["m00"] > 0:
                cx = int(M["m10"] / M["m00"])
                cv2.circle(frame, (cx, cy), 8, (255, 0, 255), -1)

            for start, end, far in find_convexity_defects(cnt, cy, min_depth=5.0):
                cv2.line(frame, start, end, (255, 255, 0), 2)
                cv2.circle(frame, far, 5, (0, 0, 255), -1)
                cv2.circle(frame, start, 10, (125, 0, 255), -1)
                cv2.circle(frame, end, 10, (125, 0, 255), -1)
            

            cv2.drawContours(frame, [cnt], -1, (0, 255, 0), 3)




        # ---- one clean contour ----
     

        out = frame.copy()
       

        cv2.imshow("frame", out)
        cv2.imshow("skin", skin)
        cv2.imshow("seed (motion)", seed)
     
        cv2.imshow("hand_mask", combined)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()