서비스별 항목 = [VPC, EC2, RDS]

VPC
- VPC
    - Name : 해당 Name 태그 값입니다. (EX: lgf-web-vpc, 없을 경우 "-")
    - VPC ID : VPC의 ID입니다. (EX: vpc-0c8456e32ea9471ae)
    - VPC CIDR : VPC의 CIDR입니다. (EX: 192.168.128.0/18)
    - Region : 해당 리소스의 리전입니다. (EX: ap-northeast-2)

- Subnet
    - Name : 해당 리소스의 Name 태그 값입니다. (EX: lgf-web-subnet, 없을 경우 "-")
    - VPC Name / ID : 서브넷이 속한 VPC Name 태그 값과 ID입니다. (EX: lgf-web-vpc / vpc-0c8456e32ea9471ae, 없을 경우 "- / vpc-0c8456e32ea9471ae")
    - Subnet ID : 서브넷의 ID입니다.  (EX: subnet-01968fa56e64bce54)
    - Subnet CIDR : 서브넷의 CIDR 입니다. (EX: 172.31.0.0/20)
    - Sunbet Type : 해당 서브넷이 퍼블릭인지, 프라이빗인지 확인합니다. (igw 연결 여부, EX: Public)
    - Region : 해당 리소스의 리전입니다. (EX: ap-northeast-2)
    - Availability Zone : 해당 리소스의 가용영역입니다. (EX : ap-northeast-2a)
- Route Table
    - Name : 해당당 Name 태그 값입니다. (EX: lgf-web-route, 없을 경우 "-")
    - VPC Name / ID : 서브넷이 속한 VPC Name 태그 값과 ID입니다. (EX: lgf-web-vpc / vpc-0c8456e32ea9471ae, 없을 경우 "- / vpc-0c8456e32ea9471ae")
    - RouteTableID : 라우트 테이블의 ID입니다. (EX: rtb-0c8d0e9926f0dc0dd)
    - Associate Subnet : 라우트 테이블에 연결된 서브넷 목록입니다. (EX: subnet-02c28a9cd8e4b4a51, subnet-0e1f66dba0b8f3458, 메인 Route Table일 경우 "Main RTB")
    - Route : 라우트 목록입니다.
        - Destination : 라우트 대상 입니다. (EX : 172.30.0.0/16)
        - Target : 라우트 타겟 입니다. (Ex : igw-0081e2cc217b8d86c)

EC2
- EC2
    식별 및 상태
    - Name : 해당 Name 태그 값입니다. (EX: starpass-bastion, 없을 경우 "-")
    - EC2 ID : EC2의 ID입니다. (EX: i-05073d3c2fca10a6a)
    - State : EC2의 상태입니다. (EX : running)
    - EC2 Type: EC2의 인스턴스 타입입니다. (EX: m5.xlarge)
    - Region : 해당 리소스의 리전입니다. (EX: ap-northeast-2)
    - Availability Zone : 해당 리소스의 가용영역입니다. (EX : ap-northeast-2a)

    네트워크 및 연결
    - VPC : EC2의 VPC ID / Name 입니다. (EX: starpass-vpc / vpc-0b4163a5f741002f8)
    - Subnet : EC2의 Subnet ID / Name 입니다. (EX: lgf-web-subnet / subnet-01968fa56e64bce54)
    - Public IP : EC2의 public IP입니다. (EX: 13.124.151.87, 없을 경우 "-")
    - Pricate IP : EC2의 private IP입니다. (EX: 172.20.17.56)

    보안 및 권한
    - Security Groups : EC2의 Security Group Name / ID 들입니다. (EX: starpass-admin-sg / sg-01cac86f6dd63bce7, starpass-was-sg / sg-01bac86f3dd83bce7)
    - IAM Role : EC2의 IAM Role입니다. (EX: EC2-Admin, 없을 경우 "-")
    - Key Pair : EC2의 Key Pair 이름입니다. (EX: rowem-starpass, 없을 경우 "-")

    스토리지 및 이미지
    - AMI ID : EC2의 AMI ID입니다. (EX: ami-094fcbc403ae3891a)
    - Platform : EC2의 플랫폼입니다. (EX: Linux/UNIX)
    - Volumes : 볼륨 목록입니다.
        - Volume ID : 볼륨의 ID입니다. (EX: vol-051bba12cbd0408d9)
        - Volume Type : 볼륨의 유형입니다. (EX: gp2)
        - Volume GiB : 볼륨의 용량입니다. (EX: 128)
    
    관리 및 라이프사이클
    - Launch Time : EC2의 실행 시간입니다. (UTC 기준, EX: 2025-10-07T10:45:57+00:00)  
    - Detailed Monitoring : 상세 모니터링 활성 여부입니다. (EX: Disabled)

- Security Group (위의 EC2 보안그룹만)
    - SecurityGroup Name : 보안그룹 이름입니다. (EX: starpass-admin)
    - SecuirtyGroup ID : 보안그룹 ID입니다. (EX: sg-04fb7e07fe8d27f77)
    - VPC : 보안그룹의 VPC ID / Name입니다. (EX: starpass-vpc / vpc-0b4163a5f741002f8)
    - Inbound Groups :  인바운드 규칙 목록입니다.
        - Protocol : 프로토콜의 종류입니다. (EX: tcp)
        - Port Range : 포트 범위입니다. from port - to port. (EX: 10050 - 10051, 모든 트래픽(-1)일 경우 "ALL")
        - Sources : 소스 목록입니다.
            - Source : 해당 규칙의 소스입니다. (EX: 118.37.116.217/32, sg-0b46a5c41b55559fa)
            - Description : 소스에 대한 설명입니다. (Ex: FROM starpass-internal-elb-was)
    - Region : 해당 리소스의 리전입니다. (EX: ap-northeast-2)