"""
------------------------------------Facenet人脸识别----------------------------------
作者：zy0034
日期：2025-11-11
-----------------------------------------------------------------------------------
"""
import numpy as np
import torch
import math
import cv2

from robot_sound_priority_face_track_node.models_facenet.facenet import Facenet

class FaceNetInfer():
    def __init__(self):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model                = None
        

    def create_model(self, facenet_backbone, model_path):
        state_dict   = torch.load(model_path, map_location=self.device)
        self.facenet = Facenet(backbone=facenet_backbone, mode='predict').eval()
        self.facenet.load_state_dict(state_dict, strict=False)
        self.facenet_input_shape  = [160, 160, 3]
        self.facenet.to(self.device)

    
    def letterbox_image(self, image, size):
        ih, iw, _   = np.shape(image)
        w, h        = size
        scale       = min(w/iw, h/ih)
        nw          = int(iw*scale)
        nh          = int(ih*scale)

        image       = cv2.resize(image, (nw, nh))
        new_image   = np.ones([size[1], size[0], 3]) * 128
        new_image[(h-nh)//2:nh+(h-nh)//2, (w-nw)//2:nw+(w-nw)//2] = image
        return new_image
    

    """
    人脸对齐: 通过旋转图像使双眼连线保持水平，并同步变换关键点坐标！
    """
    def Alignment(self, img, landmark):
        if landmark.shape[0]==68:
            x = landmark[36,0] - landmark[45,0]
            y = landmark[36,1] - landmark[45,1]
        elif landmark.shape[0]==5:
            x = landmark[0,0] - landmark[1,0]
            y = landmark[0,1] - landmark[1,1]
        # 眼睛连线相对于水平线的倾斜角
        if x==0:
            angle = 0
        else: 
            # 计算它的弧度制
            angle = math.atan(y/x)*180/math.pi

        center = (img.shape[1]//2, img.shape[0]//2)
        
        RotationMatrix = cv2.getRotationMatrix2D(center, angle, 1)
        # 仿射函数
        new_img = cv2.warpAffine(img,RotationMatrix,(img.shape[1],img.shape[0])) 

        RotationMatrix = np.array(RotationMatrix)
        new_landmark = []
        for i in range(landmark.shape[0]):
            pts = []    
            pts.append(RotationMatrix[0,0]*landmark[i,0]+RotationMatrix[0,1]*landmark[i,1]+RotationMatrix[0,2])
            pts.append(RotationMatrix[1,0]*landmark[i,0]+RotationMatrix[1,1]*landmark[i,1]+RotationMatrix[1,2])
            new_landmark.append(pts)

        new_landmark = np.array(new_landmark)

        return new_img, new_landmark


    def run_inference(self, image, faces):
        #   Facenet编码部分-开始
        face_encodings = []
        for boxes_conf_landm in faces:
            boxes_conf_landm    = np.maximum(boxes_conf_landm, 0)
            crop_img            = image[int(boxes_conf_landm[1]):int(boxes_conf_landm[3]), int(boxes_conf_landm[0]):int(boxes_conf_landm[2])]
            landmark            = np.reshape(boxes_conf_landm[5:],(5,2)) - np.array([int(boxes_conf_landm[0]),int(boxes_conf_landm[1])])
            crop_img_align, _   = self.Alignment(crop_img, landmark)

            crop_img_align = np.array(self.letterbox_image(np.uint8(crop_img_align),(self.facenet_input_shape[1],self.facenet_input_shape[0])))/255 
            crop_img_align = crop_img_align.transpose(2, 0, 1)
            crop_img_align = np.expand_dims(crop_img_align, 0)

            with torch.no_grad():
                crop_img_tensor = torch.from_numpy(crop_img_align).type(torch.FloatTensor)
                crop_img_tensor = crop_img_tensor.to(self.device)
                face_encoding = self.facenet(crop_img_tensor)[0].cpu().numpy()
                face_encodings.append(face_encoding)
            
        return face_encodings
    


