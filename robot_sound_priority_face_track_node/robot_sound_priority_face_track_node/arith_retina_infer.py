"""
------------------------------------Retina人脸检测----------------------------------
作者：zy0034
日期：2025-11-11
-----------------------------------------------------------------------------------
"""
import numpy as np
import torch
from itertools import product as product
import numpy as np
from math import ceil

from robot_sound_priority_face_track_node.models_retina.retinaface import RetinaFace



def check_keys(model, pretrained_state_dict):
    ckpt_keys = set(pretrained_state_dict.keys())
    model_keys = set(model.state_dict().keys())
    used_pretrained_keys = model_keys & ckpt_keys
    unused_pretrained_keys = ckpt_keys - model_keys
    missing_keys = model_keys - ckpt_keys
    print('Missing keys:{}'.format(len(missing_keys)))
    print('Unused checkpoint keys:{}'.format(len(unused_pretrained_keys)))
    print('Used keys:{}'.format(len(used_pretrained_keys)))
    assert len(used_pretrained_keys) > 0, 'load NONE from pretrained checkpoint'
    return True


def remove_prefix(state_dict, prefix):
    ''' Old style model is stored with all names of parameters sharing common prefix 'module.' '''
    print('remove prefix \'{}\''.format(prefix))
    f = lambda x: x.split(prefix, 1)[-1] if x.startswith(prefix) else x
    return {f(key): value for key, value in state_dict.items()}


def load_model(model, pretrained_path, load_to_cpu):
    print('Loading pretrained model from {}'.format(pretrained_path))
    if load_to_cpu:
        pretrained_dict = torch.load(pretrained_path, map_location=lambda storage, loc: storage)
    else:
        device = torch.cuda.current_device()
        pretrained_dict = torch.load(pretrained_path, map_location=lambda storage, loc: storage.cuda(device))
    if "state_dict" in pretrained_dict.keys():
        pretrained_dict = remove_prefix(pretrained_dict['state_dict'], 'module.')
    else:
        pretrained_dict = remove_prefix(pretrained_dict, 'module.')
    check_keys(model, pretrained_dict)
    model.load_state_dict(pretrained_dict, strict=False)
    return model


    # Adapted from https://github.com/Hakuyume/chainer-ssd
def decode(loc, priors, variances):
    """Decode locations from predictions using priors to undo
    the encoding we did for offset regression at train time.
    Args:
        loc (tensor): location predictions for loc layers,
            Shape: [num_priors,4]
        priors (tensor): Prior boxes in center-offset form.
            Shape: [num_priors,4].
        variances: (list[float]) Variances of priorboxes
    Return:
        decoded bounding box predictions
    """
    boxes = torch.cat((
        priors[:, :2] + loc[:, :2] * variances[0] * priors[:, 2:],
        priors[:, 2:] * torch.exp(loc[:, 2:] * variances[1])), 1)
    boxes[:, :2] -= boxes[:, 2:] / 2
    boxes[:, 2:] += boxes[:, :2]
    return boxes


def decode_landm(pre, priors, variances):
    """Decode landm from predictions using priors to undo
    the encoding we did for offset regression at train time.
    Args:
        pre (tensor): landm predictions for loc layers,
            Shape: [num_priors,10]
        priors (tensor): Prior boxes in center-offset form.
            Shape: [num_priors,4].
        variances: (list[float]) Variances of priorboxes
    Return:
        decoded landm predictions
    """
    landms = torch.cat((priors[:, :2] + pre[:, :2] * variances[0] * priors[:, 2:],
                        priors[:, :2] + pre[:, 2:4] * variances[0] * priors[:, 2:],
                        priors[:, :2] + pre[:, 4:6] * variances[0] * priors[:, 2:],
                        priors[:, :2] + pre[:, 6:8] * variances[0] * priors[:, 2:],
                        priors[:, :2] + pre[:, 8:10] * variances[0] * priors[:, 2:],
                        ), dim=1)
    return landms


def py_cpu_nms(dets, thresh):
    """Pure Python NMS baseline."""
    x1 = dets[:, 0]
    y1 = dets[:, 1]
    x2 = dets[:, 2]
    y2 = dets[:, 3]
    scores = dets[:, 4]

    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]

    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])

        w = np.maximum(0.0, xx2 - xx1 + 1)
        h = np.maximum(0.0, yy2 - yy1 + 1)
        inter = w * h
        ovr = inter / (areas[i] + areas[order[1:]] - inter)

        inds = np.where(ovr <= thresh)[0]
        order = order[inds + 1]
    return keep


#-------------------------------工具类(PriorBox)------------------------------------------
class Anchors(object):
    def __init__(self, cfg, image_size=None, phase='train'):
        super(Anchors, self).__init__()
        self.min_sizes    = cfg['min_sizes']
        self.steps        = cfg['steps']
        self.clip         = cfg['clip']
        self.image_size   = image_size
        self.feature_maps = [[ceil(self.image_size[0]/step), ceil(self.image_size[1]/step)] for step in self.steps]
        self.name = "s"

    def forward(self):
        anchors = []
        for k, f in enumerate(self.feature_maps):
            min_sizes = self.min_sizes[k]
            for i, j in product(range(f[0]), range(f[1])):
                for min_size in min_sizes:
                    s_kx = min_size / self.image_size[1]
                    s_ky = min_size / self.image_size[0]
                    dense_cx = [x * self.steps[k] / self.image_size[1] for x in [j + 0.5]]
                    dense_cy = [y * self.steps[k] / self.image_size[0] for y in [i + 0.5]]
                    for cy, cx in product(dense_cy, dense_cx):
                        anchors += [cx, cy, s_kx, s_ky]

        # back to torch land
        output = torch.Tensor(anchors).view(-1, 4)
        if self.clip:
            output.clamp_(max=1, min=0)
        return output


#--------------------------------------------------------------------------
class RetinaInfer():
    def __init__(self, confidence, nms, score, top_k, faceMax):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model                = None
        self.confidence_threshold = confidence 
        self.nms_threshold        = nms
        self.score_threshold      = score
        self.top_k                = top_k
        self.faceMax              = faceMax


    def create_mode(self, cfg, model_path):
        net        = RetinaFace(cfg)
        self.cfg   = cfg
        self.model = load_model(net, model_path, False)
        self.model.eval()
        self.model.to(self.device)
        print("Finished Loading model!")


    def run_inference(self, img):
        #--------1-preprocss------
        im_height, im_width, _ = img.shape
        scale = torch.Tensor([img.shape[1], img.shape[0], img.shape[1], img.shape[0]])
        img  -= (104, 117, 123)
        img   = img.transpose(2, 0, 1)
        img   = torch.from_numpy(img).unsqueeze(0)
        img   = img.to(self.device)
        scale = scale.to(self.device)

        #--------2-infer---------
        #time_start = time.time() 
        loc, conf, landms = self.model(img) 
        #time_end = time.time()
        #print('Retina Net forward time: {:.4f} ms'.format((time_end - time_start) * 1000))

        #--------3-post process-----
        results = self.postprocess(
                                    loc, conf, landms, 
                                    cfg=self.cfg, 
                                    image_size=(im_height, im_width),
                                    confidence_threshold = self.confidence_threshold,
                                    nms_threshold        = self.nms_threshold,
                                    score_threshold      = self.score_threshold,
                                    top_k                = self.top_k,
                                    faceMax              = self.faceMax
                                    )
        return results      
    

    def postprocess(self, loc, conf, landms, cfg, image_size, confidence_threshold=0.02, nms_threshold=0.4, score_threshold=0.6, top_k=5000, faceMax=750):
        """
        RetinaFace 模型输出的后处理函数
        
        参数:
            loc: 模型输出的边界框回归结果 [1, num_priors, 4]
            conf: 模型输出的置信度 [1, num_priors, 2]
            landms: 模型输出的关键点坐标 [1, num_priors, 10]
            cfg: 模型配置字典
            image_size: 输入图像尺寸 (height, width)
            confidence_threshold: 置信度阈值
            top_k: 保留检测结果的最大数量
            nms_threshold: NMS 阈值
            keep_top_k: NMS 后保留的最大检测结果数
        
        返回:
            N x 15（4, 1, 5*2）
            dets: 最终的检测结果数组，每行格式为 [x1, y1, x2, y2, score, x5_landmarks...]
        """
        device = loc.device
        im_height, im_width = image_size
        
        # 生成先验框
        priorbox = Anchors(cfg, image_size=(im_height, im_width))
        priors   = priorbox.forward().to(device)
        prior_data = priors.data
        
        # 解码边界框
        boxes = decode(loc.data.squeeze(0), prior_data, cfg['variance'])
        scale = torch.Tensor([im_width, im_height, im_width, im_height]).to(device)
        boxes = boxes * scale
        
        # 解码关键点
        landms = decode_landm(landms.data.squeeze(0), prior_data, cfg['variance'])
        scale1 = torch.Tensor([
            im_width, im_height, im_width, im_height, im_width,
            im_height, im_width, im_height, im_width, im_height
        ]).to(device)
        landms = landms * scale1
        
        # 转换为 NumPy 数组
        boxes  = boxes.cpu().numpy()
        landms = landms.cpu().numpy()
        scores = conf.squeeze(0).data.cpu().numpy()[:, 1]
        
        # 过滤低置信度检测结果
        inds   = np.where(scores > confidence_threshold)[0]
        boxes  = boxes[inds]
        landms = landms[inds]
        scores = scores[inds]
        
        # 保留 top-K 结果
        order = scores.argsort()[::-1][:top_k]
        boxes = boxes[order]
        landms = landms[order]
        scores = scores[order]
        
        # NMS 处理
        dets   = np.hstack((boxes, scores[:, np.newaxis])).astype(np.float32, copy=False)
        keep   = py_cpu_nms(dets, nms_threshold)
        dets   = dets[keep, :]
        landms = landms[keep]
        scores = scores[keep]
        
        # 保留最终检测结果
        dets   = dets[:faceMax, :]
        landms = landms[:faceMax, :]
        scores = scores[:faceMax]

        # 输出得分高的
        inds   = np.where(scores > score_threshold)[0]
        dets   = dets[inds, :]
        landms = landms[inds, :]
        
        # 合并边界框、置信度和关键点
        dets = np.concatenate((dets, landms), axis=1)
        return dets
    
