"""
Cross Account 클라이언트

대상 계정 정보를 조회하고 Assume Role 체인을 수행합니다.
"""

import json
import base64
import logging
import boto3
from dataclasses import dataclass
from typing import Optional
from Crypto.Cipher import AES

from .config import settings

logger = logging.getLogger(__name__)


@dataclass
class AccountInfo:
    """계정 정보 데이터 클래스"""
    account_id: str
    account_name: str
    cross_account_role_name: str
    external_id: str
    delete_flag: str
    account_status_aws: str
    assume_role_type: str  # "User" 또는 "Role"
    
    @classmethod
    def from_dict(cls, data: dict) -> 'AccountInfo':
        return cls(
            account_id=data.get('account_id', ''),
            account_name=data.get('account_name', ''),
            cross_account_role_name=data.get('cross_account_role_name', ''),
            external_id=data.get('external_id', ''),
            delete_flag=data.get('delete_flag', '0'),
            account_status_aws=data.get('account_status_aws', ''),
            assume_role_type=data.get('assume_role_type', 'Role')
        )


@dataclass
class AssumeRoleCredentials:
    """Assume Role 자격 증명"""
    access_key_id: str
    secret_access_key: str
    session_token: str
    
    def to_dict(self) -> dict:
        return {
            'aws_access_key_id': self.access_key_id,
            'aws_secret_access_key': self.secret_access_key,
            'aws_session_token': self.session_token
        }


class ParameterStoreClient:
    """Parameter Store 클라이언트"""
    
    def __init__(self, region_name: str = 'ap-northeast-2'):
        self.region_name = region_name
        self.ssm_client = boto3.client('ssm', region_name=region_name)
        self._cache = {}
        self._caller_identity = None
    
    def get_caller_identity(self) -> dict:
        """현재 사용 중인 자격 증명 정보를 반환합니다."""
        if self._caller_identity is None:
            try:
                sts = boto3.client('sts', region_name=self.region_name)
                self._caller_identity = sts.get_caller_identity()
                logger.info(f"SSM Parameter Store caller identity:")
                logger.info(f"  Account: {self._caller_identity.get('Account')}")
                logger.info(f"  ARN: {self._caller_identity.get('Arn')}")
                logger.info(f"  UserId: {self._caller_identity.get('UserId')}")
            except Exception as e:
                logger.error(f"Failed to get caller identity: {str(e)}")
                self._caller_identity = {}
        return self._caller_identity
    
    def get_parameter(self, name: str, with_decryption: bool = True) -> str:
        """Parameter Store에서 파라미터 값을 가져옵니다."""
        if name in self._cache:
            return self._cache[name]
        
        # 첫 번째 파라미터 조회 시 caller identity 로깅
        if not self._caller_identity:
            self.get_caller_identity()
        
        try:
            logger.debug(f"Getting SSM parameter: {name}")
            response = self.ssm_client.get_parameter(
                Name=name,
                WithDecryption=with_decryption
            )
            value = response['Parameter']['Value']
            self._cache[name] = value
            return value
        except Exception as e:
            logger.error(f"Failed to get parameter {name}: {str(e)}")
            logger.error(f"  (Using credentials from account: {self._caller_identity.get('Account', 'unknown')})")
            raise
    
    def get_cross_account_user_credentials(self) -> dict:
        """Cross Account User 자격 증명을 가져옵니다."""
        return {
            'access_key': self.get_parameter(settings.CROSS_ACCOUNT_USER_ACCESS_KEY_PARAM),
            'secret_key': self.get_parameter(settings.CROSS_ACCOUNT_USER_SECRET_KEY_PARAM)
        }
    
    def get_cross_account_role_info(self) -> dict:
        """Cross Account Role 정보를 가져옵니다."""
        return {
            'role_arn': self.get_parameter(settings.CROSS_ACCOUNT_ROLE_ARN_PARAM),
            'external_id': self.get_parameter(settings.CROSS_ACCOUNT_ROLE_EXTERNAL_ID_PARAM)
        }


class CrossAccountClient:
    """Cross Account 클라이언트 - 계정 정보 조회 및 Assume Role 체인"""
    
    def __init__(self, region_name: str = 'ap-northeast-2'):
        self.region_name = region_name
        self.lambda_client = boto3.client('lambda', region_name=region_name)
        self.kms_client = boto3.client('kms', region_name=region_name)
        self.param_store = ParameterStoreClient(region_name)
        
        # Cross Account STS Lambda ARN
        self.sts_lambda_arn = settings.CROSS_ACCOUNT_STS_LAMBDA_ARN
    
    def get_account_info(self, account_id: str) -> AccountInfo:
        """
        대상 계정 정보를 조회합니다.
        
        Args:
            account_id: AWS 계정 ID
        
        Returns:
            AccountInfo 객체
        """
        logger.info(f"Getting account info for {account_id}")
        
        # Lambda 함수 호출
        payload = {"accountId": account_id}
        
        try:
            response = self.lambda_client.invoke(
                FunctionName=self.sts_lambda_arn,
                InvocationType='RequestResponse',
                Payload=json.dumps(payload)
            )
            
            result = json.loads(response['Payload'].read())
            logger.info(f"Lambda response success: {result.get('success')}")
            
            if not result.get('success'):
                raise ValueError(f"Failed to get account info: {result.get('error', 'Unknown error')}")
            
            # 암호화된 데이터 복호화
            accounts = self._decrypt_response(result)
            
            if not accounts:
                raise ValueError(f"No account found for {account_id}")
            
            # 첫 번째 계정 정보 반환
            account_info = AccountInfo.from_dict(accounts[0])
            logger.info(f"Account info retrieved: {account_info.account_name} ({account_info.assume_role_type})")
            
            return account_info
            
        except Exception as e:
            logger.error(f"Error getting account info: {str(e)}")
            raise
    
    def _decrypt_response(self, result: dict) -> list:
        """Lambda 응답을 복호화합니다."""
        if 'encryptedData' not in result:
            raise ValueError("No encrypted data in response")
        
        # Base64 디코딩
        encrypted_data = base64.b64decode(result['encryptedData'])
        encrypted_key = base64.b64decode(result['encryptedKey'])
        nonce = base64.b64decode(result['nonce'])
        tag = base64.b64decode(result['tag'])
        
        # KMS로 키 복호화
        kms_response = self.kms_client.decrypt(CiphertextBlob=encrypted_key)
        plaintext_key = kms_response['Plaintext']
        
        # AES-GCM 복호화
        cipher = AES.new(plaintext_key, AES.MODE_GCM, nonce=nonce)
        decrypted_data = cipher.decrypt_and_verify(encrypted_data, tag)
        
        # JSON 파싱
        return json.loads(decrypted_data.decode('utf-8'))
    
    def assume_role_for_account(
        self, 
        account_info: AccountInfo,
        session_name: str = 'ResourceExportSession'
    ) -> AssumeRoleCredentials:
        """
        대상 계정에 대한 Assume Role 체인을 수행합니다.
        
        assume_role_type에 따라:
        - "User": 특정 User → 대상 계정 Role
        - "Role": 특정 User → 특정 Role → 대상 계정 Role
        
        Args:
            account_info: 계정 정보
            session_name: 세션 이름
        
        Returns:
            최종 Assume Role 자격 증명
        """
        logger.info(f"Starting assume role chain for {account_info.account_id} (type: {account_info.assume_role_type})")
        
        # 1단계: 특정 User로 세션 생성
        user_credentials = self.param_store.get_cross_account_user_credentials()
        user_session = boto3.Session(
            aws_access_key_id=user_credentials['access_key'],
            aws_secret_access_key=user_credentials['secret_key'],
            region_name=self.region_name
        )
        
        if account_info.assume_role_type == 'User':
            # User 타입: User → 대상 계정 Role
            return self._assume_target_role(
                session=user_session,
                account_info=account_info,
                session_name=session_name
            )
        else:
            # Role 타입: User → 특정 Role → 대상 계정 Role
            # 2단계: 특정 Role로 Assume
            role_info = self.param_store.get_cross_account_role_info()
            intermediate_credentials = self._assume_role(
                session=user_session,
                role_arn=role_info['role_arn'],
                external_id=role_info['external_id'],
                session_name=f"{session_name}-Intermediate"
            )
            
            # 중간 세션 생성
            intermediate_session = boto3.Session(
                aws_access_key_id=intermediate_credentials.access_key_id,
                aws_secret_access_key=intermediate_credentials.secret_access_key,
                aws_session_token=intermediate_credentials.session_token,
                region_name=self.region_name
            )
            
            # 3단계: 대상 계정 Role로 Assume
            return self._assume_target_role(
                session=intermediate_session,
                account_info=account_info,
                session_name=session_name
            )
    
    def _assume_role(
        self,
        session: boto3.Session,
        role_arn: str,
        external_id: Optional[str] = None,
        session_name: str = 'AssumeRoleSession'
    ) -> AssumeRoleCredentials:
        """Assume Role을 수행합니다."""
        sts_client = session.client('sts')
        
        assume_params = {
            'RoleArn': role_arn,
            'RoleSessionName': session_name,
            'DurationSeconds': 3600
        }
        
        if external_id:
            assume_params['ExternalId'] = external_id
        
        response = sts_client.assume_role(**assume_params)
        credentials = response['Credentials']
        
        logger.info(f"Assumed role: {role_arn}")
        
        return AssumeRoleCredentials(
            access_key_id=credentials['AccessKeyId'],
            secret_access_key=credentials['SecretAccessKey'],
            session_token=credentials['SessionToken']
        )
    
    def _assume_target_role(
        self,
        session: boto3.Session,
        account_info: AccountInfo,
        session_name: str
    ) -> AssumeRoleCredentials:
        """대상 계정의 Role로 Assume합니다."""
        target_role_arn = f"arn:aws:iam::{account_info.account_id}:role/{account_info.cross_account_role_name}"
        
        return self._assume_role(
            session=session,
            role_arn=target_role_arn,
            external_id=account_info.external_id,
            session_name=session_name
        )


# 싱글톤 인스턴스
cross_account_client = CrossAccountClient()
